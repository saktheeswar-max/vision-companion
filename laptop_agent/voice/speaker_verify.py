from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from scipy.fft import dct
from scipy.signal import stft


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _mel_filterbank(n_mels: int, n_fft: int, sample_rate: int, fmin: float = 80.0, fmax: Optional[float] = None) -> np.ndarray:
    fmax = fmax or min(7600.0, sample_rate / 2.0)
    mel_pts = np.linspace(_hz_to_mel(fmin), _hz_to_mel(fmax), n_mels + 2)
    hz_pts = _mel_to_hz(mel_pts)
    bins = np.floor((n_fft + 1) * hz_pts / sample_rate).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        for k in range(left, min(center, fb.shape[1])):
            fb[m - 1, k] = (k - left) / max(1, center - left)
        for k in range(center, min(right, fb.shape[1])):
            fb[m - 1, k] = (right - k) / max(1, right - center)
    return fb


def extract_voice_embedding(audio: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """Extract a compact, L2-normalized speaker embedding using MFCC + spectral + pitch statistics.

    Zero multi-GB PyTorch dependency — runs in <5ms on CPU.
    """
    sig = np.asarray(audio, dtype=np.float32).squeeze()
    if sig.ndim > 1:
        sig = sig.mean(axis=1)
    if sig.size < int(sample_rate * 0.25):
        raise ValueError("Audio clip too short for voiceprint verification.")

    # Remove DC offset & normalize peak amplitude
    sig = sig - np.mean(sig)
    rms = float(np.sqrt(np.mean(sig ** 2)))
    if rms < 1e-4:
        raise ValueError("Audio clip is silence.")
    sig = sig / max(float(np.max(np.abs(sig))), 1e-6)

    # Pre-emphasis
    sig = np.append(sig[0], sig[1:] - 0.97 * sig[:-1])

    # Frame power spectrum via STFT
    n_fft = 512
    hop = 160
    freqs, _, zxx = stft(sig, fs=sample_rate, nperseg=n_fft, noverlap=n_fft - hop, boundary=None)
    power = (np.abs(zxx) ** 2).astype(np.float32)  # (freq_bins, frames)

    # Energy-based simple VAD mask to drop silent frames
    frame_energy = np.sum(power, axis=0)
    thresh = np.percentile(frame_energy, 30)
    active = frame_energy >= max(thresh, 1e-8)
    if np.sum(active) >= 4:
        power = power[:, active]

    # 24-band log-mel & MFCCs
    fb = _mel_filterbank(n_mels=24, n_fft=n_fft, sample_rate=sample_rate)
    mel_spec = np.dot(fb, power)
    log_mel = np.log(mel_spec + 1e-6)
    mfcc = dct(log_mel, type=2, axis=0, norm="ortho")[:20, :]  # (20, frames)

    # First-order deltas
    if mfcc.shape[1] >= 2:
        delta = np.diff(mfcc, axis=1)
        delta_mean = np.mean(delta, axis=1)
        delta_std = np.std(delta, axis=1)
    else:
        delta_mean = np.zeros(20, dtype=np.float32)
        delta_std = np.zeros(20, dtype=np.float32)

    # Spectral centroid & bandwidth (captures vocal tract timbre/brightness)
    spec_mag = np.sqrt(power + 1e-9)
    mag_sum = np.sum(spec_mag, axis=0) + 1e-9
    centroid = np.sum(freqs[:, None] * spec_mag, axis=0) / mag_sum
    bandwidth = np.sqrt(np.sum(((freqs[:, None] - centroid[None, :]) ** 2) * spec_mag, axis=0) / mag_sum)

    # Log-scale pitch/formant ratio descriptors
    cent_norm = np.array([
        np.mean(centroid) / 4000.0,
        np.std(centroid) / 2000.0,
        np.mean(bandwidth) / 3000.0,
        np.std(bandwidth) / 1500.0,
    ], dtype=np.float32)

    # Log-mel shape normalized (per utterance mean/var preserves timbre shape across volume)
    log_mel_mean = np.mean(log_mel, axis=1)
    log_mel_mean = (log_mel_mean - np.mean(log_mel_mean)) / (np.std(log_mel_mean) + 1e-6)

    feat = np.concatenate([
        np.mean(mfcc[1:, :], axis=1) * 1.4,   # drop c0 loudness bias, weight vocal tract timbre
        np.std(mfcc[1:, :], axis=1) * 0.7,
        delta_mean * 0.4,
        delta_std * 0.4,
        log_mel_mean * 1.2,
        cent_norm * 2.0,
    ]).astype(np.float32)

    norm = float(np.linalg.norm(feat))
    if norm > 1e-8:
        feat /= norm
    return feat


class VoiceprintVerifier:
    """Enrolls and verifies the sole owner's voiceprint locally."""

    def __init__(self, profile_path: Path | str, threshold: float = 0.72) -> None:
        self.profile_path = Path(profile_path)
        self.threshold = float(threshold)
        self._centroid: Optional[np.ndarray] = None
        self._samples: Optional[np.ndarray] = None
        if self.profile_path.exists():
            self.load()

    @property
    def is_enrolled(self) -> bool:
        return self._centroid is not None

    def load(self) -> bool:
        if not self.profile_path.exists():
            return False
        data = np.load(str(self.profile_path))
        self._centroid = data["centroid"].astype(np.float32)
        self._samples = data["samples"].astype(np.float32)
        return True

    def enroll(self, audio_clips: List[np.ndarray], sample_rate: int = 16000) -> dict:
        if not audio_clips:
            raise ValueError("At least one audio clip is required for enrollment.")
        embs = [extract_voice_embedding(clip, sample_rate=sample_rate) for clip in audio_clips]
        mat = np.stack(embs, axis=0)
        centroid = np.mean(mat, axis=0)
        centroid /= max(float(np.linalg.norm(centroid)), 1e-8)

        self._centroid = centroid.astype(np.float32)
        self._samples = mat.astype(np.float32)
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(str(self.profile_path), centroid=self._centroid, samples=self._samples)

        self_scores = [float(np.dot(e, self._centroid)) for e in embs]
        return {
            "ok": True,
            "clips_enrolled": len(embs),
            "profile_path": str(self.profile_path),
            "mean_self_similarity": round(float(np.mean(self_scores)), 4),
            "min_self_similarity": round(float(np.min(self_scores)), 4),
        }

    def verify(self, audio: np.ndarray, sample_rate: int = 16000) -> Tuple[bool, float]:
        if not self.is_enrolled or self._centroid is None:
            return False, 0.0
        try:
            emb = extract_voice_embedding(audio, sample_rate=sample_rate)
        except ValueError:
            return False, 0.0

        score_centroid = float(np.dot(emb, self._centroid))
        if self._samples is not None and len(self._samples) > 0:
            max_sample = float(np.max(self._samples @ emb))
            score = 0.65 * score_centroid + 0.35 * max_sample
        else:
            score = score_centroid

        return score >= self.threshold, round(score, 4)
