import logging
import multiprocessing as mp
from dataclasses import dataclass
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Event
from queue import Empty, Full
from time import perf_counter

import numpy as np

from .config import SAMPLE_RATE, AsrConfig

logger = logging.getLogger("app.audio.asr")
START_TIMEOUT_S = 300


class FasterWhisperRunner:
    def __init__(self, cfg: AsrConfig) -> None:
        from faster_whisper import WhisperModel

        self.cfg = cfg
        self.model = WhisperModel(
            cfg.model,
            device=cfg.device,
            compute_type=cfg.compute_type,
            cpu_threads=cfg.cpu_threads,
        )

    def transcribe_array(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(
            audio,
            language=self.cfg.language,
            beam_size=self.cfg.beam_size,
            vad_filter=self.cfg.vad_filter,
            temperature=self.cfg.temperature,
            condition_on_previous_text=self.cfg.condition_on_previous_text,
        )
        return "".join(seg.text for seg in segments).strip()

    def warmup(self) -> None:
        segments, _ = self.model.transcribe(
            np.zeros(SAMPLE_RATE, dtype=np.float32),
            language=self.cfg.language,
            beam_size=1,
            temperature=0.0,
            max_new_tokens=1,
            vad_filter=False,
        )
        for _ in segments:
            pass


@dataclass(frozen=True, slots=True)
class AsrRequest:
    utterance_id: str
    audio: np.ndarray
    enqueued_at: float


@dataclass(frozen=True, slots=True)
class AsrResult:
    utterance_id: str
    text: str
    queue_wait_ms: float
    asr_latency_ms: float
    error: str | None = None


@dataclass(frozen=True, slots=True)
class WorkerReady:
    load_s: float = 0.0
    warmup_s: float = 0.0
    error: str | None = None


def _asr_worker_main(
    config: AsrConfig, requests: Queue, results: Queue, stopping: Event
) -> None:
    try:
        started = perf_counter()
        runner = FasterWhisperRunner(config)
        loaded = perf_counter()
        runner.warmup()
        ready = WorkerReady(loaded - started, perf_counter() - loaded)
    except Exception as exc:
        results.put(WorkerReady(error=f"{type(exc).__name__}: {exc}"), timeout=1)
        return
    results.put(ready, timeout=1)

    while not stopping.is_set():
        try:
            request: AsrRequest = requests.get(timeout=0.1)
        except Empty:
            continue
        started = perf_counter()
        error = None
        try:
            text = runner.transcribe_array(request.audio)
        except Exception as exc:
            text = ""
            error = type(exc).__name__
        result = AsrResult(
            request.utterance_id,
            text,
            (started - request.enqueued_at) * 1000,
            (perf_counter() - started) * 1000,
            error,
        )
        while not stopping.is_set():
            try:
                results.put(result, timeout=0.1)
                break
            except Full:
                continue


class AsrWorkerClient:
    def __init__(self, cfg: AsrConfig) -> None:
        self.cfg = cfg
        ctx = mp.get_context("spawn")
        self._requests = ctx.Queue(cfg.queue_size)
        self._results = ctx.Queue(cfg.queue_size)
        self._stopping = ctx.Event()
        self._process = ctx.Process(
            target=_asr_worker_main,
            args=(cfg, self._requests, self._results, self._stopping),
            name="audio-asr",
            daemon=True,
        )
        self._closed = False
        self.submitted = 0
        self.dropped = 0

    def start(self) -> None:
        self._process.start()
        deadline = perf_counter() + START_TIMEOUT_S
        while perf_counter() < deadline:
            try:
                ready: WorkerReady = self._results.get(timeout=0.1)
            except Empty:
                self._check_alive()
                continue
            if ready.error:
                raise RuntimeError(f"ASR initialization failed: {ready.error}")
            logger.info(
                "ASR %s ready (load %.2fs, warmup %.2fs)",
                self.cfg.model,
                ready.load_s,
                ready.warmup_s,
            )
            return
        raise TimeoutError("ASR initialization timed out")

    def _check_alive(self) -> None:
        if not self._process.is_alive():
            raise RuntimeError(f"ASR worker exited (code {self._process.exitcode})")

    def submit(self, utterance_id: str, audio: np.ndarray) -> bool:
        self._check_alive()
        try:
            self._requests.put_nowait(AsrRequest(utterance_id, audio, perf_counter()))
        except Full:
            self.dropped += 1
            return False
        self.submitted += 1
        return True

    def poll_results(self) -> list[AsrResult]:
        results = []
        for _ in range(self.cfg.queue_size):
            try:
                results.append(self._results.get_nowait())
            except Empty:
                break
        self._check_alive()
        return results

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stopping.set()
        if self._process.pid is not None:
            self._process.join(timeout=2)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=2)
            if self._process.is_alive():
                self._process.kill()
                self._process.join(timeout=2)
        for channel in (self._requests, self._results):
            channel.cancel_join_thread()
            channel.close()
        self._process.close()
