"""Your-own-tracks routes of the practice web app (practice_app/track_jobs.py).

YouTube, Ableton Live and Planning Center are replaced with stand-ins; the
jobs, storage, key rules and safety checks are the real code.
"""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "practice_app"))
import track_jobs  # noqa: E402
from ableton_mcp.song_flow.key_compare import MAJOR  # noqa: E402

PLAN, ITEM = "88500111", "i6"
SONG = {"title": "Worthy Of My Song", "key": "C", "chart_key": "A", "item_id": ITEM}


def _profile(tonic):
    total = sum(MAJOR)
    return [MAJOR[(pc - tonic) % 12] / total for pc in range(12)]


def _wav(path: Path, seconds: float = 2.0) -> Path:
    t = np.arange(int(44100 * seconds)) / 44100
    soundfile.write(str(path), 0.1 * np.sin(2 * np.pi * 440 * t), 44100)
    return path


class FakePCO:
    async def list_plan_attachments(self, service_type_id, plan_id):
        return [
            {"attachment_id": "dl", "filename": "Worthy.wav", "downloadable": True},
            {"attachment_id": "so", "filename": "Worthy - C.m4a", "downloadable": False},
        ]


@pytest.fixture
def env(tmp_path, monkeypatch):
    def fake_download(video_id, out_dir, progress):
        out_dir.mkdir(parents=True, exist_ok=True)
        return _wav(out_dir / f"song [{video_id}].wav")

    def fake_analyze(path):  # every recording "is in D"
        return {"profile": _profile(2), "key_estimate": {"key": "D", "margin": 0.3}, "duration_sec": 2.0}

    fetched = []

    async def fake_church_profile(client, attachment_id, filename):
        fetched.append(attachment_id)
        return _profile(0)  # the church plays it in C

    async def fake_transposer(src, out, shift, progress):
        shutil.copy(src, out)
        return out

    monkeypatch.setattr(track_jobs, "youtube_download", fake_download)
    monkeypatch.setattr(track_jobs, "analyze", fake_analyze)
    monkeypatch.setattr(track_jobs, "church_profile", fake_church_profile)
    store = track_jobs.SourceStore(tmp_path / "sources.json")
    app = FastAPI()
    app.include_router(track_jobs.make_track_router(store, tmp_path, tmp_path / "audio", FakePCO, fake_transposer))
    with TestClient(app) as client:
        yield client, store, fetched


def _wait(client, job):
    for _ in range(200):
        now = client.get(f"/api/jobs/{job['id']}").json()
        if now["state"] != "running":
            return now
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def _download(client):
    job = client.post(f"/api/tracks/{PLAN}/{ITEM}/youtube",
                      json={"video_id": "xC6YjpQSHBY", "title": "Official", "song_title": "Worthy"}).json()
    done = _wait(client, job)
    assert done["state"] == "done", done
    return done["result"]["source_id"]


def test_download_adds_a_source_with_its_key(env):
    client, store, _ = env
    sid = _download(client)
    src = store.list(PLAN, ITEM)[0]
    assert src["id"] == sid and src["kind"] == "youtube"
    status = track_jobs.source_status(src, SONG)
    # D -> C, from the estimate alone (the chart key A doesn't agree, so it isn't used).
    assert status == {"needed_shift": -2, "basis": "estimate", "in_key": False, "verified": False}


def test_rejects_anything_but_a_youtube_id(env):
    client, _, _ = env
    res = client.post(f"/api/tracks/{PLAN}/{ITEM}/youtube", json={"video_id": "https://evil.example/x"})
    assert res.status_code == 400


def test_compare_with_downloadable_church_file(env):
    client, store, fetched = env
    sid = _download(client)
    job = client.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/compare",
                      json={"attachment_id": "dl", "service_type_id": "1"}).json()
    done = _wait(client, job)
    assert done["result"]["shift"] == -2
    status = track_jobs.source_status(store.list(PLAN, ITEM)[0], SONG)
    assert status["basis"] == "church" and status["needed_shift"] == -2
    # A second check reuses the saved profile instead of fetching again.
    _wait(client, client.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/compare",
                              json={"attachment_id": "dl", "service_type_id": "1"}).json())
    assert fetched == ["dl"]


def test_stream_only_church_file_needs_consent(env):
    client, _, fetched = env
    sid = _download(client)
    url = f"/api/tracks/{PLAN}/{ITEM}/{sid}/compare"
    assert client.post(url, json={"attachment_id": "so", "service_type_id": "1"}).status_code == 409
    assert fetched == []
    job = client.post(url, json={"attachment_id": "so", "service_type_id": "1", "allow_stream": True}).json()
    assert _wait(client, job)["state"] == "done"
    assert fetched == ["so"]


def test_transpose_then_verify(env, monkeypatch):
    client, store, _ = env
    sid = _download(client)
    monkeypatch.setattr(track_jobs, "analyze", lambda path: {
        "profile": _profile(0), "key_estimate": {"key": "C", "margin": 0.3}, "duration_sec": 2.0})
    done = _wait(client, client.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/transpose",
                                     json={"shift": -2, "target_key": "C"}).json())
    assert done["state"] == "done", done
    moved = next(s for s in store.list(PLAN, ITEM) if s["kind"] == "transposed")
    assert moved["parent_id"] == sid and moved["shift"] == -2
    assert track_jobs.source_status(moved, SONG)["in_key"] is True
    _wait(client, client.post(f"/api/tracks/{PLAN}/{ITEM}/{moved['id']}/compare",
                              json={"attachment_id": "dl", "service_type_id": "1"}).json())
    moved = next(s for s in store.list(PLAN, ITEM) if s["kind"] == "transposed")
    assert track_jobs.source_status(moved, SONG) == {"needed_shift": 0, "basis": "church", "in_key": True, "verified": True}


def test_transpose_that_changed_the_length_is_discarded(env, tmp_path):
    client, store, _ = env
    sid = _download(client)

    async def stretching_transposer(src, out, shift, progress):
        return _wav(out, seconds=6.0)  # Live warped at the wrong tempo

    app = FastAPI()
    app.include_router(track_jobs.make_track_router(store, tmp_path, tmp_path / "audio", FakePCO, stretching_transposer))
    with TestClient(app) as other:
        done = _wait(other, other.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/transpose",
                                       json={"shift": -2, "target_key": "C"}).json())
    assert done["state"] == "failed" and "changed its speed" in done["error"]
    assert [s["kind"] for s in store.list(PLAN, ITEM)] == ["youtube"]
    assert not list((tmp_path / "audio").rglob("*to C*"))


def test_transpose_rejects_a_zero_shift(env):
    client, _, _ = env
    sid = _download(client)
    assert client.post(f"/api/tracks/{PLAN}/{ITEM}/{sid}/transpose", json={"shift": 0}).status_code == 400


def test_delete_removes_source_and_file(env):
    client, store, _ = env
    sid = _download(client)
    path = Path(store.list(PLAN, ITEM)[0]["path"])
    assert client.delete(f"/api/tracks/{PLAN}/{ITEM}/{sid}").status_code == 200
    assert store.list(PLAN, ITEM) == [] and not path.exists()


def test_chart_key_backs_up_a_matching_estimate():
    src = {"kind": "youtube", "key_estimate": {"key": "A"}, "checks": []}
    assert track_jobs.source_status(src, SONG)["basis"] == "chart"
    assert track_jobs.source_status(src, SONG)["needed_shift"] == 3
