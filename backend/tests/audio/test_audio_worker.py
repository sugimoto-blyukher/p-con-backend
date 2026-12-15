from multiprocessing.queues import Queue
from multiprocessing.synchronize import Event

import numpy as np
import pytest

from audio import asr
from audio.asr import AsrWorkerClient, WorkerReady
from audio.config import AsrConfig


def exit_after_request(
    _config: AsrConfig, requests: Queue, results: Queue, _stopping: Event
) -> None:
    results.put(WorkerReady(), timeout=1)
    requests.get(timeout=5)
    raise SystemExit(17)


def keep_requests_queued(
    _config: AsrConfig, _requests: Queue, results: Queue, stopping: Event
) -> None:
    results.put(WorkerReady(), timeout=1)
    stopping.wait(timeout=10)


def test_worker_unexpected_exit_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "_asr_worker_main", exit_after_request)
    worker = AsrWorkerClient(AsrConfig())
    try:
        worker.start()
        assert worker.submit("id", np.zeros(512, dtype=np.float32))
        worker._process.join(timeout=5)
        with pytest.raises(RuntimeError, match="exited .*17"):
            worker.poll_results()
    finally:
        worker.close()
        worker.close()


def test_worker_rejects_incoming_request_when_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(asr, "_asr_worker_main", keep_requests_queued)
    worker = AsrWorkerClient(AsrConfig(queue_size=1))
    try:
        worker.start()
        assert worker.submit("id1", np.zeros(512, dtype=np.float32))
        assert not worker.submit("id2", np.zeros(512, dtype=np.float32))
        assert (worker.submitted, worker.dropped) == (1, 1)
    finally:
        worker.close()
