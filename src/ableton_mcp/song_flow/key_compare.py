"""Key estimates and key comparison from chroma profiles.

A *profile* is a song's average pitch-class energy (12 numbers, C..B,
summing to 1), from librosa's CQT chroma over the whole recording.

- :func:`estimate_key` matches a profile against the Krumhansl-Kessler
  major and minor key profiles. Expect 70-80 % accuracy on real mixes; the
  usual mistakes are the relative key and keys a 4th/5th away.
- :func:`compare_profiles` finds how many semitones one recording sits
  from another by rotating one profile against the other (the
  optimal-transposition-index idea). Two recordings of the same song share
  their harmony, so this is much more reliable than comparing two separate
  key guesses — use it to check a transposed track against a reference.
"""
from __future__ import annotations

from typing import Any, Sequence

NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]


def chroma_profile(path: str, sr: int = 22050) -> list[float]:
    """Average chroma of an audio file (any format librosa/ffmpeg can read)."""
    import librosa
    import numpy as np

    y, _ = librosa.load(path, sr=sr, mono=True)
    if y.size == 0:
        raise ValueError(f"empty audio: {path}")
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=2048)
    prof = chroma.mean(axis=1)
    total = float(prof.sum())
    return [float(v) / total for v in prof] if total > 0 else [1 / 12] * 12


def _corr(a: Sequence[float], b: Sequence[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = sum((x - ma) ** 2 for x in a) ** 0.5
    db = sum((y - mb) ** 2 for y in b) ** 0.5
    return num / (da * db) if da and db else 0.0


def _rotate(profile: Sequence[float], tonic: int) -> list[float]:
    """The key profile for ``tonic`` (template is written for C)."""
    return [profile[(pc - tonic) % 12] for pc in range(12)]


def key_name(tonic: int, minor: bool) -> str:
    return NAMES[tonic % 12] + ("m" if minor else "")


def estimate_key(profile: Sequence[float]) -> dict[str, Any]:
    """Best-matching major/minor key: ``{key, tonic, minor, correlation, margin, alternatives}``.

    ``margin`` is how far the best key's correlation beats the runner-up;
    under ~0.05 the guess is shaky.
    """
    scores = sorted(
        ((_corr(profile, _rotate(tmpl, t)), t, minor)
         for minor, tmpl in ((False, MAJOR), (True, MINOR)) for t in range(12)),
        reverse=True,
    )
    best, second = scores[0], scores[1]
    return {
        "key": key_name(best[1], best[2]),
        "tonic": best[1],
        "minor": best[2],
        "correlation": round(best[0], 3),
        "margin": round(best[0] - second[0], 3),
        "alternatives": [key_name(t, m) for _, t, m in scores[1:4]],
    }


def wrap_shift(semitones: int) -> int:
    """Into -5..+6 (the shortest way round, tritone up)."""
    s = semitones % 12
    return s - 12 if s > 6 else s


def compare_profiles(mine: Sequence[float], reference: Sequence[float]) -> dict[str, Any]:
    """Semitones to move ``mine`` so it lines up with ``reference``.

    Returns ``{shift, correlation, margin}``; ``shift == 0`` means the two
    recordings are already in the same key. ``margin`` is the lead over the
    next-best shift; below ~0.1 treat the answer as uncertain.
    """
    scores = sorted(
        ((_corr([mine[(pc - s) % 12] for pc in range(12)], reference), s) for s in range(12)),
        reverse=True,
    )
    return {
        "shift": wrap_shift(scores[0][1]),
        "correlation": round(scores[0][0], 3),
        "margin": round(scores[0][0] - scores[1][0], 3),
    }


def shift_between(source_key: str, target_key: str) -> int | None:
    """Semitones from ``source_key`` to ``target_key`` (-5..+6).

    When the modes differ (G major vs Em) the source is read as its
    relative key first, so G -> Em is 0, not -3.
    """
    from ..practice_audit import parse_key

    src, tgt = parse_key(source_key), parse_key(target_key)
    if not (src and tgt):
        return None
    tonic = src[0]
    if src[1] != tgt[1]:
        tonic = tonic - 3 if tgt[1] else tonic + 3
    return wrap_shift(tgt[0] - tonic)
