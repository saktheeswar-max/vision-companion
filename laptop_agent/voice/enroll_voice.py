from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from brain.config import get_settings
from laptop_agent.voice.speaker_verify import VoiceprintVerifier

SAMPLE_RATE = 16000
CLIP_SECONDS = 3.5

PROMPTS = [
    "Hey Vision, activate Stark protocol.",
    "Vision, what is the status of my current project?",
    "Remind me to check my Google Drive vault tomorrow morning.",
    "Vision, open my workspace and give me a quick briefing.",
    "Only my voice should unlock Vision security.",
]


def record_clip(seconds: float = CLIP_SECONDS, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    audio = sd.rec(int(seconds * sample_rate), samplerate=sample_rate, channels=1, dtype="float32")
    sd.wait()
    return audio.squeeze()


def run_enrollment() -> None:
    cfg = get_settings()
    verifier = VoiceprintVerifier(cfg.voiceprint_path, threshold=cfg.voice_verify_threshold)

    print("=" * 60)
    print("  VISION VOICEPRINT LOCK — OWNER ENROLLMENT")
    print("=" * 60)
    print(f"Saving voiceprint to: {cfg.voiceprint_path}")
    print("Speak naturally at normal distance. Each clip records 3.5 seconds.\n")

    clips = []
    for idx, phrase in enumerate(PROMPTS, start=1):
        input(f"[{idx}/{len(PROMPTS)}] Press ENTER, then say: \"{phrase}\" ")
        print("  ● Recording...")
        clip = record_clip()
        rms = float(np.sqrt(np.mean(clip ** 2)))
        if rms < 0.005:
            print("  ! Very quiet audio detected — retrying this prompt.")
            clip = record_clip()
        clips.append(clip)
        print("  ✓ Captured.\n")
        time.sleep(0.2)

    stats = verifier.enroll(clips, sample_rate=SAMPLE_RATE)
    print("Enrollment complete!")
    print(f"  Clips saved: {stats['clips_enrolled']}")
    print(f"  Self-similarity avg: {stats['mean_self_similarity']} (threshold: {cfg.voice_verify_threshold})")

    print("\n--- Quick Live Verification ---")
    input("Press ENTER and say: \"Hey Vision, verify my voice.\" ")
    print("  ● Listening...")
    test_clip = record_clip(3.0)
    ok, score = verifier.verify(test_clip, sample_rate=SAMPLE_RATE)
    status = "UNLOCKED (OWNER VERIFIED)" if ok else "LOCKED (TRY RE-ENROLLING OR LOWERING THRESHOLD)"
    print(f"  Result: {status} | similarity={score:.3f}")


if __name__ == "__main__":
    run_enrollment()
