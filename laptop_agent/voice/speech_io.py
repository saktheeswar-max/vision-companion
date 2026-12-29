from __future__ import annotations

import base64
import time
from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000


class SpeechIO:
    """Handles command recording, transcription, and amplitude-synced neural TTS playback."""

    def __init__(self, voice: str = "en-GB-RyanNeural") -> None:
        self.voice = voice

    def record_command(
        self,
        max_seconds: float = 8.0,
        silence_seconds: float = 1.1,
        initial_silence_timeout: float = 4.5,
        threshold: float = 0.015,
        on_amplitude: Optional[Callable[[float], None]] = None,
    ) -> np.ndarray:
        import sounddevice as sd

        block_frames = int(SAMPLE_RATE * 0.1)
        max_blocks = int(max_seconds / 0.1)
        max_silence = int(silence_seconds / 0.1)
        max_initial_silence = int(initial_silence_timeout / 0.1)

        chunks = []
        heard_speech = False
        silence_count = 0

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block_frames) as stream:
            for block_idx in range(max_blocks):
                data, _ = stream.read(block_frames)
                frame = data[:, 0].copy()
                chunks.append(frame)
                rms = float(np.sqrt(np.mean(frame ** 2)))
                if on_amplitude:
                    on_amplitude(min(1.0, rms * 14.0))
                if rms >= threshold:
                    heard_speech = True
                    silence_count = 0
                elif heard_speech:
                    silence_count += 1
                    if silence_count >= max_silence:
                        break
                elif block_idx + 1 >= max_initial_silence:
                    break

        if on_amplitude:
            on_amplitude(0.05)
        if not heard_speech:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    def transcribe(self, audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> str:
        if audio.size < int(sample_rate * 0.3):
            return ""
        try:
            import speech_recognition as sr

            pcm16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
            rec = sr.Recognizer()
            audio_data = sr.AudioData(pcm16.tobytes(), sample_rate, 2)
            return rec.recognize_google(audio_data).strip()
        except Exception:
            return ""

    def play_mp3_bytes(
        self,
        mp3_bytes: bytes,
        on_amplitude: Optional[Callable[[float], None]] = None,
    ) -> bool:
        if not mp3_bytes:
            return False
        try:
            import miniaudio
            import sounddevice as sd

            decoded = miniaudio.decode(
                mp3_bytes,
                output_format=miniaudio.SampleFormat.FLOAT32,
                nchannels=1,
                sample_rate=24000,
            )
            samples = np.frombuffer(decoded.samples, dtype=np.float32)
            if samples.size == 0:
                return False

            chunk_size = 1200  # 50ms chunks for silky HUD core sync
            with sd.OutputStream(samplerate=24000, channels=1, dtype="float32") as stream:
                for start in range(0, samples.size, chunk_size):
                    chunk = samples[start : start + chunk_size]
                    rms = float(np.sqrt(np.mean(chunk ** 2)))
                    if on_amplitude:
                        on_amplitude(min(1.0, rms * 4.2))
                    stream.write(chunk.reshape(-1, 1))

            if on_amplitude:
                on_amplitude(0.06)
            return True
        except Exception:
            # Fallback visual simulation if audio playback backend is unavailable
            if on_amplitude:
                for i in range(18):
                    on_amplitude(0.2 + 0.5 * abs(np.sin(i * 0.7)))
                    time.sleep(0.05)
                on_amplitude(0.06)
            return False

    def play_base64_mp3(
        self,
        b64: str,
        on_amplitude: Optional[Callable[[float], None]] = None,
    ) -> bool:
        if not b64:
            return False
        return self.play_mp3_bytes(base64.b64decode(b64), on_amplitude=on_amplitude)
