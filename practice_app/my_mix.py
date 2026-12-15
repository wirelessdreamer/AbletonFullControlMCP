"""Make my mix: split an in-key track into parts and write a practice pack.

The pack lands where the player already looks —
``<pack root>/<date> <service>/<Title> - <Key>/`` — so the song shows up as
Ready on the Services page and opens in the player:

- ``full_mix.wav`` / ``no_vocals.wav``
- ``<part>_boost_(no|with)_vocals.wav`` for every part (``make_variations``)
- ``<part>_minus_(no|with)_vocals.wav`` ("without me") and
  ``<part>_solo_(no|with)_vocals.wav`` ("just me") for your instrument

Demucs caches its split by file content, so rebuilding after a preference
change (another instrument, another boost level) only remixes.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Callable

from ableton_mcp.bounce.mix import mix_stems_to_master
from ableton_mcp.song_flow.variations import _is_vocal_stem, make_variations
from ableton_mcp.stems.demucs import split_stems

_split_lock = asyncio.Lock()  # one Demucs run at a time (GPU memory)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def part_mixes(stems: list[dict[str, Any]], part: str, out_dir: Path) -> list[str]:
    """"Without me" and "just me" mixes for one part, with and without vocals."""
    names = [s["name"] for s in stems]
    if part not in names:
        return []
    vocals = [s["path"] for s in stems if _is_vocal_stem(s["name"])]
    others = [s["path"] for s in stems if s["name"] != part and not _is_vocal_stem(s["name"])]
    mine = [s["path"] for s in stems if s["name"] == part]
    written = []
    for label, paths in (
        (f"{part}_minus_no_vocals", others),
        (f"{part}_minus_with_vocals", others + vocals),
        (f"{part}_solo_no_vocals", mine),
        (f"{part}_solo_with_vocals", mine + vocals),
    ):
        out = out_dir / f"{label}.wav"
        mix_stems_to_master(paths, out, normalize=True, headroom_db=0.1, subtype="PCM_16")
        written.append(out.name)
    return written


def add_to_setlist(setlist_dir: Path, name: str, date: str | None, song_id: str, position: int) -> None:
    """Keep the setlist's song order in service order."""
    meta = _read_json(setlist_dir / "setlist.json")
    positions = {**meta.get("positions", {}), song_id: position}
    _write_json(setlist_dir / "setlist.json", {
        **meta, "name": meta.get("name") or name, "date": meta.get("date") or date,
        "positions": positions,
        "song_order": sorted(positions, key=lambda sid: positions[sid]),
    })


async def build_pack(
    src: Path,
    song_dir: Path,
    *,
    part: str | None,
    boost_db: float,
    meta: dict[str, Any],
    progress: Callable[[str], None],
) -> dict[str, Any]:
    """Split ``src`` (cached), then write the practice pack into ``song_dir``."""
    if _split_lock.locked():
        progress("Waiting for another mix to finish…")
    async with _split_lock:
        progress("Splitting the track into instrument parts (Demucs)…")
        stems = [{"name": s.name, "path": s.path} for s in await split_stems(str(src))]
    progress("Mixing your practice tracks…")
    song_dir.mkdir(parents=True, exist_ok=True)
    result = await asyncio.to_thread(
        make_variations, stems, song_dir, boost_db=boost_db, attenuation_db=-3.0,
        output_set="practice_pack", encode_mp3=False,
    )
    if result.get("status") != "ok":
        raise RuntimeError(result.get("error") or "mixing failed")
    (song_dir / "original.wav").replace(song_dir / "full_mix.wav")  # the name the player reads
    extra = await asyncio.to_thread(part_mixes, stems, part, song_dir) if part else []
    _write_json(song_dir / "meta.json", {
        **_read_json(song_dir / "meta.json"), **meta, "boost_db": boost_db, "status": "ready",
        "parts": [s["name"] for s in stems],
    })
    return {"song_dir": str(song_dir), "files": result["n_variations"] + len(extra)}
