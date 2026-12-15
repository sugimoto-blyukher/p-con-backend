import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from .config import FRAME_SAMPLES, SAMPLE_RATE, VadConfig


class VadBackend:
    frame_samples: int
    name: str

    def process(self, pcm_bytes: bytes) -> tuple[bool, float, float]:
        """1フレームのint16 PCMを受け取り (is_speech, prob, infer_ms) を返す"""
        raise NotImplementedError

    def reset(self) -> None:
        pass


class SileroVadBackend(VadBackend):
    name = "silero"
    frame_samples = FRAME_SAMPLES  # 32ms @ 16kHz

    def __init__(self, threshold: float = 0.5) -> None:
        import torch
        from silero_vad import load_silero_vad

        torch.set_num_threads(1)
        self._torch = torch
        self.threshold = threshold
        self.model = load_silero_vad(onnx=True)

    def process(self, pcm_bytes: bytes) -> tuple[bool, float, float]:
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        tensor = self._torch.from_numpy(audio)
        t0 = time.perf_counter_ns()
        prob = float(self.model(tensor, SAMPLE_RATE).item())
        infer_ms = (time.perf_counter_ns() - t0) / 1e6
        return prob >= self.threshold, prob, infer_ms

    def reset(self) -> None:
        if hasattr(self.model, "reset_states"):
            self.model.reset_states()


@dataclass
class VadFrameStatus:
    state: str
    is_speech: bool
    probability: float
    level: float
    infer_ms: float


@dataclass
class SpeechSegment:
    audio: np.ndarray  # float32 16kHz mono
    speech_start_t: float
    speech_end_t: float
    commit_t: float
    overflow_count: int
    vad_inference_ms_mean: float
    vad_frames: int
    start_offset_s: float = 0.0
    end_offset_s: float = 0.0
    end_reason: str = "silence"


class VadSegmenter:
    """フレーム単位のVAD結果から発話区間を切り出すステートマシン"""

    def __init__(self, backend: VadBackend, cfg: VadConfig) -> None:
        self.backend = backend
        self.cfg = cfg
        self.frame_samples = backend.frame_samples
        self.frame_ms = (self.frame_samples / SAMPLE_RATE) * 1000.0
        self.frame_s = self.frame_samples / SAMPLE_RATE

        pre_roll_frames = max(0, int(round(cfg.pre_roll_ms / self.frame_ms)))
        self._min_speech_frames = max(1, int(round(cfg.min_speech_ms / self.frame_ms)))
        self._hangover_frames = max(1, int(round(cfg.hangover_ms / self.frame_ms)))
        self._min_utterance_frames = max(
            1, int(round(cfg.min_utterance_ms / self.frame_ms))
        )
        self._max_utterance_frames = max(
            1, int(round((cfg.max_utterance_s * 1000.0) / self.frame_ms))
        )
        self._tail_keep_frames = max(0, int(round(cfg.tail_keep_ms / self.frame_ms)))

        self._pre_roll: deque[bytes] = deque(maxlen=pre_roll_frames)
        self.state = "IDLE"
        self._total_frames_fed: int = 0
        self._candidate_frames: list[bytes] = []
        self._candidate_start_t: float = 0.0
        self._candidate_start_frame: int = 0
        self._candidate_overflows: int = 0
        self._candidate_vad_ms: float = 0.0

        self._utterance_frames: list[bytes] = []
        self._utterance_start_frame: int = 0
        self._trailing_silence_frames: int = 0
        self._active_speech_frames: int = 0
        self._speech_start_t: float = 0.0
        self._last_speech_t: float = 0.0
        self._overflow_count: int = 0
        self._vad_ms_sum: float = 0.0
        self._vad_frames: int = 0

        self.discarded_short_count: int = 0
        self._resync_silence_remaining = 0

    def reset(self, reset_backend: bool = True, reset_clock: bool = False) -> None:
        self._pre_roll.clear()
        self._resync_silence_remaining = 0
        self.state = "IDLE"
        if reset_clock:
            self._total_frames_fed = 0
        self._candidate_frames.clear()
        self._candidate_overflows = 0
        self._candidate_vad_ms = 0.0
        self._utterance_frames.clear()
        self._trailing_silence_frames = 0
        self._active_speech_frames = 0
        self._speech_start_t = 0.0
        self._last_speech_t = 0.0
        self._overflow_count = 0
        self._vad_ms_sum = 0.0
        self._vad_frames = 0
        if reset_backend:
            self.backend.reset()

    def interrupt(self, frame_end_t: float) -> SpeechSegment | None:
        segment = None
        if self.state != "IDLE":
            self._overflow_count += 1
            segment = self._commit(frame_end_t, "frame_loss")
        self.reset()
        self._resync_silence_remaining = self._hangover_frames
        return segment

    def _compute_level(self, pcm_bytes: bytes) -> float:
        samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(samples * samples))) / 32768.0
        return min(1.0, rms * 8.0)

    def _commit(self, commit_t: float, reason: str = "silence") -> SpeechSegment | None:
        trim_count = max(0, self._trailing_silence_frames - self._tail_keep_frames)
        frames = (
            self._utterance_frames[:-trim_count]
            if trim_count > 0
            else list(self._utterance_frames)
        )
        active_frames = self._active_speech_frames
        speech_start_t = self._speech_start_t
        speech_end_t = self._last_speech_t
        overflow_count = self._overflow_count
        vad_mean = self._vad_ms_sum / self._vad_frames if self._vad_frames > 0 else 0.0
        vad_frames = self._vad_frames
        start_offset_s = self._utterance_start_frame * self.frame_s
        end_offset_s = start_offset_s + len(frames) * self.frame_s

        self.state = "IDLE"
        self._utterance_frames.clear()
        self._trailing_silence_frames = 0
        self._active_speech_frames = 0
        self._overflow_count = 0
        self._vad_ms_sum = 0.0
        self._vad_frames = 0

        if active_frames < self._min_utterance_frames or not frames:
            self.discarded_short_count += 1
            return None

        raw = b"".join(frames)
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        return SpeechSegment(
            audio=audio,
            speech_start_t=speech_start_t,
            speech_end_t=speech_end_t,
            commit_t=commit_t,
            overflow_count=overflow_count,
            vad_inference_ms_mean=vad_mean,
            vad_frames=vad_frames,
            start_offset_s=start_offset_s,
            end_offset_s=end_offset_s,
            end_reason=reason,
        )

    def feed_frame(
        self, pcm_bytes: bytes, frame_end_t: float, overflow: bool = False
    ) -> tuple[VadFrameStatus, SpeechSegment | None]:
        frame_idx = self._total_frames_fed
        self._total_frames_fed += 1

        is_speech, prob, infer_ms = self.backend.process(pcm_bytes)
        level = self._compute_level(pcm_bytes)
        segment: SpeechSegment | None = None

        if self._resync_silence_remaining:
            # Wait for a clean boundary before accepting another utterance.
            if is_speech:
                self._resync_silence_remaining = self._hangover_frames
            else:
                self._resync_silence_remaining -= 1
        elif self.state == "IDLE":
            if is_speech:
                if not self._candidate_frames:
                    self._candidate_start_t = frame_end_t - self.frame_s
                    self._candidate_start_frame = frame_idx
                self._candidate_frames.append(pcm_bytes)
                self._candidate_overflows += int(overflow)
                self._candidate_vad_ms += infer_ms

                if len(self._candidate_frames) >= self._min_speech_frames:
                    self.state = "SPEAKING"
                    pre_roll_len = len(self._pre_roll)
                    self._utterance_start_frame = max(
                        0, self._candidate_start_frame - pre_roll_len
                    )
                    self._utterance_frames = (
                        list(self._pre_roll) + self._candidate_frames
                    )
                    self._active_speech_frames = len(self._candidate_frames)
                    self._trailing_silence_frames = 0
                    self._speech_start_t = self._candidate_start_t
                    self._last_speech_t = frame_end_t
                    self._overflow_count = self._candidate_overflows
                    self._vad_ms_sum = self._candidate_vad_ms
                    self._vad_frames = len(self._candidate_frames)
                    self._candidate_frames.clear()
                    self._candidate_overflows = 0
                    self._candidate_vad_ms = 0.0
                    self._pre_roll.clear()
            else:
                if self._candidate_frames:
                    self.discarded_short_count += 1
                    for f in self._candidate_frames:
                        self._pre_roll.append(f)
                    self._candidate_frames.clear()
                    self._candidate_overflows = 0
                    self._candidate_vad_ms = 0.0
                self._pre_roll.append(pcm_bytes)

        elif self.state == "SPEAKING":
            self._utterance_frames.append(pcm_bytes)
            self._overflow_count += int(overflow)
            self._vad_ms_sum += infer_ms
            self._vad_frames += 1

            if is_speech:
                self._active_speech_frames += 1
                self._last_speech_t = frame_end_t
                self._trailing_silence_frames = 0
            else:
                self.state = "TRAILING_SILENCE"
                self._trailing_silence_frames = 1

            if len(self._utterance_frames) >= self._max_utterance_frames:
                segment = self._commit(frame_end_t, "max_duration")

        elif self.state == "TRAILING_SILENCE":
            self._utterance_frames.append(pcm_bytes)
            self._overflow_count += int(overflow)
            self._vad_ms_sum += infer_ms
            self._vad_frames += 1

            if is_speech:
                self.state = "SPEAKING"
                self._active_speech_frames += 1
                self._last_speech_t = frame_end_t
                self._trailing_silence_frames = 0
            else:
                self._trailing_silence_frames += 1
                if (
                    self._trailing_silence_frames >= self._hangover_frames
                    or len(self._utterance_frames) >= self._max_utterance_frames
                ):
                    reason = (
                        "silence"
                        if self._trailing_silence_frames >= self._hangover_frames
                        else "max_duration"
                    )
                    segment = self._commit(frame_end_t, reason)

        if segment is None:
            if (
                self.state == "TRAILING_SILENCE"
                and self._trailing_silence_frames >= self._hangover_frames
            ):
                segment = self._commit(frame_end_t, "silence")
            elif (
                self.state != "IDLE"
                and len(self._utterance_frames) >= self._max_utterance_frames
            ):
                segment = self._commit(frame_end_t, "max_duration")

        status = VadFrameStatus(
            state=self.state,
            is_speech=is_speech,
            probability=prob,
            level=level,
            infer_ms=infer_ms,
        )
        return status, segment
