from __future__ import annotations

import collections
import threading
import time
from typing import Callable, Deque, Optional

import numpy as np

from laptop_agent.voice.speaker_verify import VoiceprintVerifier

SAMPLE_RATE = 16000
BLOCK_SIZE = 1600  # 100ms frames
PRE_ROLL_BLOCKS = 8  # 0.8s context before speech start
MAX_UTTERANCE_BLOCKS = 35  # 3.5s max wake clip


class WakeWordListener:
    """Low-CPU microphone listener gated by VAD + wake phrase + owner VoiceprintVerifier."""

    def __init__(
        self,
        verifier: VoiceprintVerifier,
        on_wake: Callable[[str, float], None],
        on_rejected: Optional[Callable[[float], None]] = None,
        wake_phrases: tuple[str, ...] = ("vision", "hey vision", "ok vision"),
        energy_threshold: float = 0.018,
    ) -> None:
        self.verifier = verifier
        self.on_wake = on_wake
        self.on_rejected = on_rejected
        self.wake_phrases = tuple(p.lower() for p in wake_phrases)
        self.energy_threshold = energy_threshold
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._paused = threading.Event()
        self._clear_requested = threading.Event()
        self._ignore_until: float = 0.0

    def pause(self) -> None:
        self._paused.set()
        self._clear_requested.set()

    def resume(self, cooldown: float = 1.2) -> None:
        self._ignore_until = time.monotonic() + max(0.0, cooldown)
        self._clear_requested.set()
        self._paused.clear()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="vision-wake-listener")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _transcribe_quick(self, clip: np.ndarray) -> str:
        try:
            import speech_recognition as sr

            pcm16 = np.clip(clip * 32767.0, -32768, 32767).astype(np.int16)
            rec = sr.Recognizer()
            audio_data = sr.AudioData(pcm16.tobytes(), SAMPLE_RATE, 2)
            return rec.recognize_google(audio_data).lower().strip()
        except Exception:
            return ""

    def _handle_clip(self, clip: np.ndarray) -> None:
        if self._paused.is_set() or time.monotonic() < self._ignore_until:
            return
        # Stage 1: Owner Voiceprint Lock (fast local check before any network call)
        if self.verifier.is_enrolled:
            ok, score = self.verifier.verify(clip, sample_rate=SAMPLE_RATE)
            if not ok:
                if self.on_rejected:
                    self.on_rejected(score)
                return
        else:
            score = -1.0  # Not enrolled yet

        # Stage 2: Wake phrase detection
        transcript = self._transcribe_quick(clip)
        if not transcript or self._paused.is_set() or time.monotonic() < self._ignore_until:
            return
        if any(p in transcript for p in self.wake_phrases):
            self.on_wake(transcript, score)

    def _loop(self) -> None:
        import sounddevice as sd

        pre_roll: Deque[np.ndarray] = collections.deque(maxlen=PRE_ROLL_BLOCKS)
        collecting: list[np.ndarray] = []
        silence_blocks = 0

        def callback(indata, frames, time_info, status):
            nonlocal collecting, silence_blocks
            if self._clear_requested.is_set():
                collecting = []
                pre_roll.clear()
                silence_blocks = 0
                self._clear_requested.clear()
            if self._stop_event.is_set() or self._paused.is_set() or time.monotonic() < self._ignore_until:
                return
            frame = indata[:, 0].copy()
            rms = float(np.sqrt(np.mean(frame ** 2)))

            if not collecting:
                pre_roll.append(frame)
                if rms >= self.energy_threshold:
                    collecting = list(pre_roll)
                    collecting.append(frame)
                    silence_blocks = 0
            else:
                collecting.append(frame)
                if rms < self.energy_threshold * 0.7:
                    silence_blocks += 1
                else:
                    silence_blocks = 0

                if silence_blocks >= 6 or len(collecting) >= MAX_UTTERANCE_BLOCKS:
                    clip = np.concatenate(collecting)
                    collecting = []
                    pre_roll.clear()
                    silence_blocks = 0
                    threading.Thread(target=self._handle_clip, args=(clip,), daemon=True).start()

        try:
            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_SIZE,
                channels=1,
                dtype="float32",
                callback=callback,
            ):
                while not self._stop_event.is_set():
                    time.sleep(0.15)
        except Exception:
            # No mic or audio device error — stay silent without crashing GUI
            return
