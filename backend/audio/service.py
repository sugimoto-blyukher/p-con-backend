import logging
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from queue import Empty
from threading import Event, Lock, Thread
from time import perf_counter
from uuid import uuid4

from .asr import AsrResult, AsrWorkerClient
from .config import AudioConfig
from .diarizer import OnlineSpeakerTracker, SpeakerEmbedder
from .microphone import Microphone
from .models import AudioEvent
from .turn_taking.detector import TurnTakingDetector
from .turn_taking.models import Utterance
from .vad import SileroVadBackend, SpeechSegment, VadSegmenter

logger = logging.getLogger("app.audio")


@dataclass(frozen=True, slots=True)
class PendingUtterance:
    speech_start_t: float
    speech_end_t: float
    commit_t: float
    end_reason: str
    cluster_key: str | None = None


class AudioService:
    def __init__(self, config: AudioConfig) -> None:
        self.config = config
        self._lifecycle_lock = Lock()
        self._stopping = Event()
        self._running = Event()
        self._thread: Thread | None = None
        self._event_lock = Lock()
        self._events: deque[AudioEvent] = deque(maxlen=config.events.queue_size)
        self._events_published = 0
        self._events_dropped = 0

    @property
    def is_running(self) -> bool:
        return self._running.is_set()

    @property
    def event_queue_dropped(self) -> int:
        with self._event_lock:
            return self._events_dropped

    def start(self) -> None:
        with self._lifecycle_lock, ExitStack() as setup:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("Audio service is already running")
            self._stopping.clear()
            with self._event_lock:
                self._events.clear()
                self._events_published = self._events_dropped = 0

            try:
                worker = AsrWorkerClient(self.config.asr)
                setup.callback(worker.close)
                worker.start()

                segmenter = VadSegmenter(
                    SileroVadBackend(self.config.vad.threshold), self.config.vad
                )
                logger.info("Silero VAD ready")
                diarization = self.config.diarization
                tracker = None
                if diarization.enabled:
                    tracker = OnlineSpeakerTracker(
                        SpeakerEmbedder(num_threads=diarization.cpu_threads),
                        similarity_threshold=diarization.similarity_threshold,
                        max_speakers=diarization.num_speakers,
                        label_order=diarization.label_order,
                    )
                    logger.info("WeSpeaker ready")
                turn_taking = self.config.turn_taking
                detector = None
                if turn_taking.enabled:
                    detector = TurnTakingDetector(turn_taking.detector_config())
                    logger.info("Sudachi turn-taking detector ready")

                microphone = Microphone(self.config)
                setup.callback(microphone.close)
                microphone.start()
                logger.info("Microphone connected")
            except Exception:
                logger.exception("Audio service initialization failed")
                raise

            cleanup = setup.pop_all()
            self._thread = Thread(
                target=self._run,
                args=(cleanup, microphone, segmenter, tracker, worker, detector),
                name="audio-pipeline",
                daemon=True,
            )
            self._running.set()
            try:
                self._thread.start()
            except Exception:
                self._running.clear()
                self._thread = None
                cleanup.close()
                raise
            logger.info("Audio service started")

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stopping.set()
            if self._thread is not None:
                self._thread.join(timeout=10)
                if self._thread.is_alive():
                    raise TimeoutError("Audio pipeline did not stop within 10 seconds")
                self._thread = None

    def poll_event(self) -> AudioEvent | None:
        with self._event_lock:
            event = self._events.popleft() if self._events else None
        if event is not None:
            logger.debug(
                "Audio event %s queue residence %.1fms",
                event.utterance_id,
                (perf_counter() - event.detected_at) * 1000,
            )
        return event

    def _run(
        self,
        cleanup: ExitStack,
        microphone: Microphone,
        segmenter: VadSegmenter,
        tracker: OnlineSpeakerTracker | None,
        worker: AsrWorkerClient,
        detector: TurnTakingDetector | None,
    ) -> None:
        pending: dict[str, PendingUtterance] = {}
        last_sequence = 0
        last_frame_t = 0.0
        last_stats_t = perf_counter()
        last_drops = (0, 0, 0, 0)

        try:
            with cleanup:
                while not self._stopping.is_set():
                    for result in worker.poll_results():
                        utterance = pending.pop(result.utterance_id)
                        self._finish(utterance, result, tracker, detector)

                    if not microphone.is_active:
                        raise RuntimeError("Microphone stream stopped unexpectedly")
                    try:
                        frame = microphone.frames.get(timeout=0.05)
                    except Empty:
                        continue

                    if frame.overflow or frame.sequence != last_sequence + 1:
                        interrupted = segmenter.interrupt(last_frame_t)
                        if interrupted is not None:
                            utterance = PendingUtterance(
                                interrupted.speech_start_t,
                                interrupted.speech_end_t,
                                perf_counter(),
                                interrupted.end_reason,
                            )
                            self._finish(
                                utterance,
                                AsrResult(uuid4().hex, "", 0.0, 0.0),
                                tracker,
                                detector,
                            )
                    last_sequence = frame.sequence
                    last_frame_t = frame.end_t
                    if not frame.overflow:
                        _, segment = segmenter.feed_frame(frame.pcm, frame.end_t)
                        if segment is not None:
                            self._submit(segment, tracker, worker, pending)

                    now = perf_counter()
                    if now - last_stats_t >= 1:
                        drops = (
                            microphone.dropped,
                            microphone.overflows,
                            worker.dropped,
                            self._events_dropped,
                        )
                        if drops != last_drops or logger.isEnabledFor(logging.DEBUG):
                            log = (
                                logger.warning if drops != last_drops else logger.debug
                            )
                            log(
                                "Audio queues: frames=%d/%d received=%d dropped=%d "
                                "overflows=%d residence=%.1fms; "
                                "ASR capacity=%d pending=%d submitted=%d dropped=%d; "
                                "events=%d/%d published=%d dropped=%d",
                                microphone.frames.qsize(),
                                microphone.frames.maxsize,
                                microphone.received,
                                drops[0],
                                drops[1],
                                (now - frame.end_t) * 1000,
                                self.config.asr.queue_size,
                                len(pending),
                                worker.submitted,
                                drops[2],
                                len(self._events),
                                self.config.events.queue_size,
                                self._events_published,
                                drops[3],
                            )
                            last_drops = drops
                        last_stats_t = now
        except Exception:
            logger.exception("Audio pipeline failed")
        finally:
            self._running.clear()
            logger.info(
                "Audio service stopped (pending ASR discarded=%d)", len(pending)
            )

    def _submit(
        self,
        segment: SpeechSegment,
        tracker: OnlineSpeakerTracker | None,
        worker: AsrWorkerClient,
        pending: dict[str, PendingUtterance],
    ) -> None:
        commit_t = perf_counter()
        utterance_id = uuid4().hex
        cluster_key = None
        if tracker is not None:
            cluster_key = tracker.assign(segment.audio).cluster_key
        if worker.submit(utterance_id, segment.audio):
            pending[utterance_id] = PendingUtterance(
                segment.speech_start_t,
                segment.speech_end_t,
                commit_t,
                segment.end_reason,
                cluster_key,
            )

    def _finish(
        self,
        pending: PendingUtterance,
        result: AsrResult,
        tracker: OnlineSpeakerTracker | None,
        detector: TurnTakingDetector | None,
    ) -> None:
        speaker_id = (
            tracker.current_label_map().get(pending.cluster_key)
            if tracker is not None and pending.cluster_key is not None
            else None
        )
        if result.error:
            logger.error(
                "Audio event %s ASR failed (%s)", result.utterance_id, result.error
            )
        valid = bool(result.text.strip()) and result.error is None
        turn = None
        if detector is not None and valid:
            turn = detector.detect(
                Utterance(
                    utterance_id=result.utterance_id,
                    speaker_id=speaker_id,
                    cluster_key=pending.cluster_key,
                    start_s=pending.speech_start_t,
                    end_s=pending.speech_end_t,
                    text=result.text,
                    model_name=self.config.asr.model,
                    is_valid=valid,
                )
            )
        detected_at = perf_counter()
        event = AudioEvent(
            utterance_id=result.utterance_id,
            timestamp=pending.speech_end_t,
            speech_start_t=pending.speech_start_t,
            speech_end_t=pending.speech_end_t,
            detected_at=detected_at,
            speaker_id=speaker_id,
            cluster_key=pending.cluster_key,
            text=result.text,
            features=tuple(turn.classification.features) if turn else (),
            turn_score=turn.score if turn else 0.0,
            is_turn_candidate=bool(
                turn and turn.is_turn_candidate and pending.end_reason != "max_duration"
            ),
            is_valid=valid,
            is_backchannel=bool(turn and turn.classification.is_backchannel),
            is_filler=bool(turn and turn.classification.is_filler),
            end_reason=pending.end_reason,
            endpoint_delay_ms=max(
                0.0, (pending.commit_t - pending.speech_end_t) * 1000
            ),
            asr_latency_ms=result.asr_latency_ms,
            queue_wait_ms=result.queue_wait_ms,
            latency_ms=max(0.0, (detected_at - pending.speech_end_t) * 1000),
        )
        with self._event_lock:
            self._events_dropped += int(len(self._events) == self._events.maxlen)
            self._events.append(event)
            self._events_published += 1

        if self.config.debug.log_events:
            logger.info(
                "Audio event %s speaker=%s reason=%s valid=%s features=%s score=%.2f "
                "candidate=%s latency=%.1fms endpoint=%.1fms ASR=%.1fms wait=%.1fms",
                event.utterance_id,
                event.speaker_id,
                event.end_reason,
                event.is_valid,
                event.features,
                event.turn_score,
                event.is_turn_candidate,
                event.latency_ms,
                event.endpoint_delay_ms,
                event.asr_latency_ms,
                event.queue_wait_ms,
            )
        if self.config.debug.log_transcription:
            logger.info("Audio transcription %s: %r", event.utterance_id, event.text)
