"""Key estimate and key comparison math (ableton_mcp.song_flow.key_compare)."""
from __future__ import annotations

import pytest

from ableton_mcp.song_flow.key_compare import (
    MAJOR,
    MINOR,
    compare_profiles,
    estimate_key,
    shift_between,
    wrap_shift,
)


def _profile(template, tonic):
    total = sum(template)
    return [template[(pc - tonic) % 12] / total for pc in range(12)]


@pytest.mark.parametrize("tonic, minor, name", [(7, False, "G"), (2, False, "D"), (10, True, "Bbm"), (9, True, "Am")])
def test_estimate_key_finds_the_template_key(tonic, minor, name):
    est = estimate_key(_profile(MINOR if minor else MAJOR, tonic))
    assert est["key"] == name
    assert est["margin"] > 0


@pytest.mark.parametrize("src, dst, shift", [(2, 0, -2), (7, 0, 5), (0, 0, 0), (0, 6, 6), (5, 0, -5)])
def test_compare_profiles_gives_semitones_to_move(src, dst, shift):
    result = compare_profiles(_profile(MAJOR, src), _profile(MAJOR, dst))
    assert result["shift"] == shift
    assert result["correlation"] == pytest.approx(1.0)


@pytest.mark.parametrize("a, b, shift", [
    ("G", "C", 5), ("D", "C", -2), ("Am", "Bbm", 1), ("G", "Em", 0), ("C", "Am", 0), ("Bbm", "Db", 0), ("C", "F#", 6),
])
def test_shift_between_keys(a, b, shift):
    assert shift_between(a, b) == shift


def test_shift_between_unknown_key():
    assert shift_between(None, "C") is None
    assert shift_between("H", "C") is None


def test_wrap_shift_range():
    assert [wrap_shift(n) for n in (7, -7, 12, 6, -6)] == [-5, 5, 0, 6, 6]
