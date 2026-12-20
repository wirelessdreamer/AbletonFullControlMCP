"""Make my mix (practice_app/my_mix.py and its routes in track_jobs.py).

Demucs is replaced by a stand-in that writes short stem files; the mixing,
pack layout, setlist order, key gate and church-file rules are the real code.
"""
from __future__ import annotations

import json
import sys
import time
from types import SimpleNamespace
from pathlib import Path

import numpy as np
import pytest
import soundfile
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "practice_app"))
import my_mix  # noqa: E402
import pco_flow  # noqa: E402
import track_jobs  # noqa: E402

PARTS = ["drums", "bass", "other", "vocals", "guitar", "piano"]
PLAN, ITEM = "88500111", "i6"


def _wav(path: Path, freq: float = 220.0) -> Path:
    t = np.arange(4410) / 44100
    soundfile.write(str(path), np.stack([0.1 * np.sin(2 * np.pi * freq * t)] * 2, axis=1), 44100)
    return path


@pytest.fixture
def fake_split(tmp_path, monkeypatch):
    calls = []

    async def split_stems(path):
        calls.append(path)
        folder = tmp_path / "stems"
        folder.mkdir(exist_ok=True)
        return [SimpleNamespace(name=n, path=str(_wav(folder / f"{n}.wav", 110 * (i + 1))))
                for i, n in enumerate(PARTS)]

    monkeypatch.setattr(my_mix, "split_stems", split_stems)
    return calls


def _build(tmp_path, part="guitar", boost=6.0):
    import asyncio
    song_dir = tmp_path / "pack" / "2026-12-20 Choir Sunday" / "Worthy Of My Song - C"
    return song_dir, asyncio.run(my_mix.build_pack(
        _wav(tmp_path / "src.wav"), song_dir, part=part, boost_db=boost,
        meta={"title": "Worthy Of My Song", "target_key": "C"}, progress=lambda m: None))


def test_build_pack_writes_the_player_layout(tmp_path, fake_split):
    song_dir, result = _build(tmp_path)
    names = {p.name for p in song_dir.glob("*.wav")}
    assert {"full_mix.wav", "no_vocals.wav", "guitar_boost_no_vocals.wav", "piano_boost_with_vocals.wav"} <= names
    assert {"guitar_minus_no_vocals.wav", "guitar_minus_with_vocals.wav",
            "guitar_solo_no_vocals.wav", "guitar_solo_with_vocals.wav"} <= names
    assert "original.wav" not in names and "vocals_boost_no_vocals.wav" not in names
    assert result["files"] == len(names)
    meta = json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["boost_db"] == 6.0 and meta["target_key"] == "C" and meta["status"] == "ready"


def test_rebuild_keeps_earlier_part_mixes(tmp_path, fake_split):
    song_dir, _ = _build(tmp_path, part="guitar")
    _build(tmp_path, part="bass", boost=9.0)
    names = {p.name for p in song_dir.glob("*.wav")}
    assert "guitar_solo_no_vocals.wav" in names and "bass_solo_no_vocals.wav" in names
    assert json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))["boost_db"] == 9.0


def test_setlist_order_follows_the_service(tmp_path):
    folder = tmp_path / "set"
    folder.mkdir()
    my_mix.add_to_setlist(folder, "Choir Sunday — 2026-12-20", "2026-12-20", "Worthy - C", 6)
    my_mix.add_to_setlist(folder, "ignored", None, "Joy - C", 1)
    meta = json.loads((folder / "setlist.json").read_text(encoding="utf-8"))
    assert meta["song_order"] == ["Joy - C", "Worthy - C"]
    assert meta["name"] == "Choir Sunday — 2026-12-20" and meta["date"] == "2026-12-20"


@pytest.mark.parametrize("prefs, expected", [
    ({"instrument": "Electric Guitar", "mix": "boost", "vocals": False, "boost_db": 6}, "g_b_nv"),
    ({"instrument": "Electric Guitar", "mix": "boost", "vocals": False, "boost_db": 9}, None),  # mixed at +6
    ({"instrument": "Electric Guitar", "mix": "minus", "vocals": True, "boost_db": 6}, "g_m_wv"),
    ({"instrument": "Electric Guitar", "mix": "solo", "vocals": False, "boost_db": 6}, "g_s_nv"),
    ({"instrument": "Bass", "mix": "minus", "vocals": False, "boost_db": 6}, None),  # not made for bass
    ({"instrument": None, "mix": "full", "vocals": True, "boost_db": 6}, "full"),
])
def test_my_mix_track_matches_preferences(prefs, expected):
    song = {"boost_db": 6.0, "tracks": {"full_mix": "full", "guitar_no_vocals": "g_b_nv",
                                        "guitar_minus_with_vocals": "g_m_wv", "guitar_solo_no_vocals": "g_s_nv"}}
    assert pco_flow.my_mix_track(song, prefs) == expected


# --- routes -----------------------------------------------------------------------

class FakePCO:
    async def list_plan_attachments(self, service_type_id, plan_id):
        return [{"attachment_id": "dl", "filename": "Worthy.mp3", "downloadable": True},
                {"attachment_id": "so", "filename": "Worthy - C.m4a", "downloadable": False}]


@pytest.fixture
def env(tmp_path, monkeypatch):
    built = []

    async def fake_builder(src, song_dir, *, part, boost_db, meta, progress):
        built.append({"src": src, "song_dir": song_dir, "part": part, "boost_db": boost_db, "meta": meta})
        song_dir.mkdir(parents=True, exist_ok=True)
        return {"song_dir": str(song_dir), "files": 16}

    async def fake_download(client, attachment_id, path):
        return _wav(path.with_suffix(".wav"))

    monkeypatch.setattr(track_jobs, "download_attachment", fake_download)
    monkeypatch.setattr(track_jobs, "analyze", lambda path: {
        "profile": [1 / 12] * 12, "key_estimate": {"key": "D", "margin": 0.3}, "duration_sec": 0.1})
    store = track_jobs.SourceStore(tmp_path / "sources.json")
    (tmp_path / "prefs.json").write_text(json.dumps(
        {"instrument": "Electric Guitar", "mix": "boost", "vocals": False, "boost_db": 9}), encoding="utf-8")
    app = FastAPI()
    app.include_router(track_jobs.make_track_router(store, tmp_path, tmp_path / "audio", FakePCO,
                                                    pack_root=tmp_path / "pack", pack_builder=fake_builder))
    with TestClient(app) as client:
        yield client, store, built, tmp_path


def _wait(client, job):
    for _ in range(200):
        now = client.get(f"/api/jobs/{job['id']}").json()
        if now["state"] != "running":
            return now
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def _add(store, **fields):
    source = {"id": "s1", "title": "Mine", "path": "x.wav", "checks": [], "profile": [0.0] * 12, **fields}
    store.put(PLAN, ITEM, source)
    return source


BODY = {"key": "C", "title": "Worthy Of My Song", "service": "Choir Sunday", "date": "2026-12-20T09:00:00Z", "position": 6}


def test_mymix_refuses_a_track_not_in_key(env):
    client, store, built, _ = env
    _add(store, kind="youtube", key_estimate={"key": "D"})
    res = client.post(f"/api/tracks/{PLAN}/{ITEM}/s1/mymix", json=BODY)
    assert res.status_code == 409 and built == []


def test_mymix_rejects_a_bad_key(env):
    client, store, _, _ = env
    _add(store, kind="transposed", target_key="C")
    assert client.post(f"/api/tracks/{PLAN}/{ITEM}/s1/mymix", json={**BODY, "key": "../x"}).status_code == 400


def test_mymix_builds_into_the_service_setlist(env):
    client, store, built, tmp_path = env
    _add(store, kind="transposed", target_key="C", shift=-2, origin_url="https://www.youtube.com/watch?v=x")
    done = _wait(client, client.post(f"/api/tracks/{PLAN}/{ITEM}/s1/mymix", json=BODY).json())
    assert done["state"] == "done", done
    assert done["result"]["setlist_id"] == "2026-12-20 Choir Sunday"
    assert done["result"]["song_id"] == "Worthy Of My Song - C"
    call = built[0]
    assert call["part"] == "guitar" and call["boost_db"] == 9.0
    assert call["meta"]["youtube_url"].endswith("v=x") and call["meta"]["pco"]["source_id"] == "s1"
    setlist = json.loads((tmp_path / "pack" / "2026-12-20 Choir Sunday" / "setlist.json").read_text(encoding="utf-8"))
    assert setlist["song_order"] == ["Worthy Of My Song - C"]


def test_church_track_must_be_downloadable(env):
    client, store, _, _ = env
    url = f"/api/tracks/{PLAN}/{ITEM}/church"
    assert client.post(url, json={"attachment_id": "so", "service_type_id": "1"}).status_code == 409
    assert store.list(PLAN, ITEM) == []


def test_church_track_becomes_an_in_key_source(env):
    client, store, built, _ = env
    url = f"/api/tracks/{PLAN}/{ITEM}/church"
    done = _wait(client, client.post(url, json={"attachment_id": "dl", "service_type_id": "1",
                                                "song_title": "Worthy", "key": "C"}).json())
    assert done["state"] == "done", done
    src = store.list(PLAN, ITEM)[0]
    assert src["kind"] == "church" and src["attachment_id"] == "dl"
    assert track_jobs.source_status(src, {"key": "C"}) == {"needed_shift": 0, "basis": "church", "in_key": True, "verified": True}
    assert client.post(url, json={"attachment_id": "dl", "service_type_id": "1"}).status_code == 409  # already added
    sid = src["id"]
    assert _wait(client, client.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/mymix", json=BODY).json())["state"] == "done"
    assert built[0]["src"] == Path(src["path"])
