from dataclasses import dataclass
from queue import Full, Queue
from time import perf_counter
from typing import Any

from .config import FRAME_SAMPLES, AudioConfig


@dataclass(frozen=True, slots=True)
class AudioFrame:
    pcm: bytes
    end_t: float
    sequence: int
    overflow: bool = False


class Microphone:
    def __init__(self, config: AudioConfig) -> None:
        self.config = config
        self.frames: Queue[AudioFrame] = Queue(config.microphone.frame_queue_size)
        self.received = 0
        self.dropped = 0
        self.overflows = 0
        self._stream: Any = None

    def _callback(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        # PortAudio's relative ADC age, expressed on the host monotonic clock.
        age = time_info.currentTime - time_info.inputBufferAdcTime
        end_t = perf_counter() - max(0.0, age - frames / self.config.sample_rate)
        overflow = bool(status.input_overflow)
        self.overflows += int(overflow)
        self.received += 1
        if frames != FRAME_SAMPLES:
            self.dropped += 1
            return
        try:
            self.frames.put_nowait(
                AudioFrame(bytes(indata), end_t, self.received, overflow)
            )
        except Full:
            self.dropped += 1

    def start(self) -> None:
        import sounddevice

        self._stream = sounddevice.RawInputStream(
            samplerate=self.config.sample_rate,
            blocksize=FRAME_SAMPLES,
            device=self.config.microphone.device,
            channels=self.config.channels,
            dtype="int16",
            callback=self._callback,
        )
        self._stream.start()

    @property
    def is_active(self) -> bool:
        return self._stream is not None and bool(self._stream.active)

    def close(self) -> None:
        if self._stream is not None:
            stream, self._stream = self._stream, None
            stream.close()
