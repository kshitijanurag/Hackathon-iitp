"""Non-blocking 16 kHz mic capture with RMS energy and 24 kHz speaker playback."""

import asyncio
import collections
import threading
from typing import Any

import numpy as np
import sounddevice as sd

INPUT_RATE = 16000
OUTPUT_RATE = 24000
CHANNELS = 1
INPUT_CHUNK_FRAMES = 512  # 32 ms per chunk at 16 kHz


def compute_rms(pcm_16bit: bytes) -> float:
    """Return root-mean-square amplitude of 16-bit PCM audio."""
    if not pcm_16bit:
        return 0.0
    samples = np.frombuffer(pcm_16bit, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)))


class AudioStreamIO:
    """Manages bidirectional PCM audio streams for earbuds/mic and speaker."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop | None = None,
        input_device: int | None = None,
        output_device: int | None = None,
    ) -> None:
        self._loop = loop or asyncio.get_running_loop()
        self.input_device = input_device if input_device is not None else self._auto_pick_input_device()
        self.output_device = output_device
        self.mic_queue: asyncio.Queue[tuple[bytes, float]] = asyncio.Queue(maxsize=150)
        self._out_buffer: collections.deque[bytes] = collections.deque()
        self._out_lock = threading.Lock()
        self._current_chunk = b""
        self._in_stream: sd.RawInputStream | None = None
        self._out_stream: sd.RawOutputStream | None = None

    @staticmethod
    def _auto_pick_input_device() -> int | None:
        """Prefer an active Bluetooth Headset mic over a silent/muted laptop mic."""
        try:
            devices = sd.query_devices()
            default_in = sd.default.device[0]
            # Check if a Bluetooth Headset mic (MME) is available and active
            for idx, dev in enumerate(devices):
                if dev["max_input_channels"] > 0 and "headset" in dev["name"].lower() and dev["hostapi"] == 0:
                    return idx
            return default_in if default_in >= 0 else None
        except Exception:  # noqa: BLE001
            return None

    def start(self) -> None:
        """Open input (16 kHz) and output (24 kHz) raw PCM streams."""
        self._in_stream = sd.RawInputStream(
            samplerate=INPUT_RATE,
            blocksize=INPUT_CHUNK_FRAMES,
            channels=CHANNELS,
            dtype="int16",
            device=self.input_device,
            callback=self._on_mic_data,
        )
        self._out_stream = sd.RawOutputStream(
            samplerate=OUTPUT_RATE,
            blocksize=1024,
            channels=CHANNELS,
            dtype="int16",
            device=self.output_device,
            callback=self._on_speaker_data,
        )
        self._in_stream.start()
        self._out_stream.start()

    def stop(self) -> None:
        """Close audio streams cleanly."""
        for stream in (self._in_stream, self._out_stream):
            if stream is not None:
                stream.stop()
                stream.close()
        self._in_stream = None
        self._out_stream = None

    def enqueue_output(self, pcm_24k: bytes) -> None:
        """Queue 24 kHz 16-bit PCM bytes for playback."""
        if not pcm_24k:
            return
        with self._out_lock:
            self._out_buffer.append(pcm_24k)

    def flush_output(self) -> None:
        """Clear queued playback audio immediately on user barge-in."""
        with self._out_lock:
            self._out_buffer.clear()
            self._current_chunk = b""

    def _on_mic_data(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        data = bytes(indata)
        rms = compute_rms(data)
        try:
            self._loop.call_soon_threadsafe(self._put_mic_nowait, (data, rms))
        except RuntimeError:
            pass

    def _put_mic_nowait(self, item: tuple[bytes, float]) -> None:
        if self.mic_queue.full():
            try:
                self.mic_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.mic_queue.put_nowait(item)

    def _on_speaker_data(self, outdata: Any, frames: int, time_info: Any, status: Any) -> None:
        bytes_needed = frames * 2  # int16 mono = 2 bytes per frame
        collected = bytearray()

        with self._out_lock:
            while len(collected) < bytes_needed:
                if not self._current_chunk:
                    if not self._out_buffer:
                        break
                    self._current_chunk = self._out_buffer.popleft()
                take = min(bytes_needed - len(collected), len(self._current_chunk))
                collected.extend(self._current_chunk[:take])
                self._current_chunk = self._current_chunk[take:]

        if len(collected) < bytes_needed:
            collected.extend(b"\x00" * (bytes_needed - len(collected)))

        outdata[:] = collected
