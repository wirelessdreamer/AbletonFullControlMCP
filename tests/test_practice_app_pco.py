"""Planning Center routes of the practice web app (practice_app/pco_flow.py)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "practice_app"))
import pco_flow  # noqa: E402

from ableton_mcp.pco import PCOError  # noqa: E402

SETLIST = {
    "plan_id": "92168976",
    "service_type_id": "1701973",
    "title": "Christmas Eve",
    "date": "2026-12-24",
    "songs": [
        {"position": 1, "title": "Homecoming", "key": "C", "chart_key": "G", "item_id": "i1",
         "song_id": "s1", "arrangement_id": "a1", "key_id": "k1", "plan_length_sec": 466},
        {"position": 2, "title": "Silent Night", "key": "C", "item_id": "i2",
         "song_id": "s2", "arrangement_id": "a2", "key_id": "k2"},
        {"position": 3, "title": "I Know A Name", "key": "C", "item_id": "i3",
         "song_id": "s3", "arrangement_id": "a3", "key_id": "k3"},
    ],
}


def _att(att_id, filename, owner_type, owner_id, downloadable=False):
    return {"attachment_id": att_id, "filename": filename, "pco_type": "AttachmentS3",
            "content_type": "audio/mpeg", "file_size": 12_000_000, "downloadable": downloadable,
            "streamable": True, "attachable_type": owner_type, "attachable_id": owner_id}


ATTACHMENTS = [
    _att("f1", "Homecoming - C - (Shortened Track).mp3", "Key", "k1"),
    _att("f2", "Homecoming - Bethel Music.mp3", "Arrangement", "a1"),
    _att("f3", "Homecoming - C - Bass Mix (Shortened Track).mp3", "Key", "k1"),
    _att("f4", "I Know a Name - C.mp3", "Key", "k3"),
]

LOCAL_SONGS = [
    {"id": "I Know A Name - C", "title": "I Know A Name", "target_key": "C", "setlist_id": "sunday",
     "tracks": {"no_vocals": "a.wav", "guitar_no_vocals": "b.wav", "guitar_with_vocals": "c.wav"}},
]


class FakeClient:
    configured = True

    def is_configured(self):
        return self.configured

    async def my_schedule(self):
        return [{"date": "2026-12-24", "plan_id": "92168976", "service_type_id": "1701973",
                 "position": "Electric Guitar", "setlist_available": True}]

    async def get_setlist(self, service_type_id, plan_id):
        return SETLIST

    async def list_plan_attachments(self, service_type_id, plan_id):
        return ATTACHMENTS


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    app.include_router(pco_flow.make_router(tmp_path, lambda: LOCAL_SONGS, FakeClient))
    return TestClient(app)


def _plan(client):
    res = client.get("/api/pco/plans/1701973/92168976")
    assert res.status_code == 200
    return {s["title"]: s for s in res.json()["songs"]}


def test_prefs_default_save_and_validate(client):
    assert client.get("/api/prefs").json()["mix"] == "boost"
    saved = client.put("/api/prefs", json={"instrument": "Bass", "mix": "minus", "vocals": True, "boost_db": 9})
    assert saved.status_code == 200
    assert client.get("/api/prefs").json()["instrument"] == "Bass"
    assert client.put("/api/prefs", json={"mix": "loud"}).status_code == 400
    assert client.put("/api/prefs", json={"instrument": "Kazoo"}).status_code == 400


def test_plan_states_before_any_choice(client):
    client.put("/api/prefs", json={"instrument": "Electric Guitar", "mix": "boost", "vocals": False})
    songs = _plan(client)
    assert songs["Homecoming"]["state"] == "choose"
    assert songs["Homecoming"]["audit"]["recommended"]["attachment_id"] == "f1"
    assert songs["Silent Night"]["state"] == "needs_track"
    # A practice pack with a guitar boost already exists for I Know A Name.
    assert songs["I Know A Name"]["state"] == "ready"
    assert songs["I Know A Name"]["local"]["track"] == "b.wav"


def test_ready_depends_on_preferences(client):
    client.put("/api/prefs", json={"instrument": "Bass", "mix": "boost", "vocals": False})
    song = _plan(client)["I Know A Name"]
    assert song["state"] == "choose"  # pack exists, but no bass boost in it
    assert song["local"]["track"] is None


def test_choices_round_trip(client):
    url = "/api/pco/choices/92168976/i1"
    assert client.put(url, json={"choice": "f2"}).status_code == 200
    assert _plan(client)["Homecoming"]["state"] == "chosen"
    client.put(url, json={"choice": "none"})
    assert _plan(client)["Homecoming"]["state"] == "needs_track"
    client.put(url, json={"choice": None})
    assert _plan(client)["Homecoming"]["choice"] is None


def test_choice_of_a_removed_file_is_dropped(client):
    client.put("/api/pco/choices/92168976/i1", json={"choice": "gone"})
    song = _plan(client)["Homecoming"]
    assert song["choice"] is None
    assert song["state"] == "choose"


def test_not_configured_returns_setup_help(tmp_path):
    class Unconfigured(FakeClient):
        configured = False

    app = FastAPI()
    app.include_router(pco_flow.make_router(tmp_path, lambda: [], Unconfigured))
    res = TestClient(app).get("/api/pco/schedule")
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "not_configured"


def test_find_local_song_requires_same_key():
    songs = [{"title": "I Know A Name", "target_key": "D"}]
    assert pco_flow.find_local_song(songs, "I Know a Name!", "C") is None
    assert pco_flow.find_local_song(songs, "I Know a Name!", "D") is songs[0]


def test_pack_without_a_key_is_never_ready(tmp_path):
    unkeyed = [{**LOCAL_SONGS[0], "target_key": None}]
    app = FastAPI()
    app.include_router(pco_flow.make_router(tmp_path, lambda: unkeyed, FakeClient))
    client = TestClient(app)
    client.put("/api/prefs", json={"instrument": "Electric Guitar", "mix": "boost", "vocals": False})
    song = _plan(client)["I Know A Name"]
    assert song["local"]["key_ok"] is False
    assert song["local"]["track"] is None
    assert song["state"] == "choose"


class ToggleClient(FakeClient):
    """A client that can be switched to 'offline' (every fetch raises)."""

    def __init__(self):
        self.fail = False

    async def my_schedule(self):
        if self.fail:
            raise PCOError("offline")
        return await super().my_schedule()

    async def get_setlist(self, service_type_id, plan_id):
        if self.fail:
            raise PCOError("offline")
        return await super().get_setlist(service_type_id, plan_id)

    async def list_plan_attachments(self, service_type_id, plan_id):
        if self.fail:
            raise PCOError("offline")
        return await super().list_plan_attachments(service_type_id, plan_id)


def _app(tmp_path, fake):
    app = FastAPI()
    app.include_router(pco_flow.make_router(tmp_path, lambda: LOCAL_SONGS, lambda: fake))
    return TestClient(app)


def test_schedule_live_then_offline_falls_back_to_cache(tmp_path):
    fake = ToggleClient()
    client = _app(tmp_path, fake)
    live = client.get("/api/pco/schedule").json()
    assert live["cache"]["source"] == "live"
    assert (tmp_path / "pco_cache" / "schedule.json").exists()

    fake.fail = True  # go offline; refresh skips the in-memory copy
    offline = client.get("/api/pco/schedule?refresh=1").json()
    assert offline["cache"]["source"] == "cache"
    assert offline["cache"]["fetched_at"] == live["cache"]["fetched_at"]
    assert offline["services"] == live["services"]


def test_plan_offline_falls_back_to_cache(tmp_path):
    fake = ToggleClient()
    client = _app(tmp_path, fake)
    live = client.get("/api/pco/plans/1701973/92168976").json()
    assert live["cache"]["source"] == "live"

    fake.fail = True
    offline = client.get("/api/pco/plans/1701973/92168976?refresh=1").json()
    assert offline["cache"]["source"] == "cache"
    assert [s["title"] for s in offline["songs"]] == [s["title"] for s in live["songs"]]


def test_offline_with_no_cache_surfaces_the_error(tmp_path):
    fake = ToggleClient()
    fake.fail = True
    res = _app(tmp_path, fake).get("/api/pco/schedule")
    assert res.status_code == 502


def test_not_configured_but_cached_serves_offline(tmp_path):
    fake = ToggleClient()
    client = _app(tmp_path, fake)
    client.get("/api/pco/schedule")  # warm the disk cache while configured
    fake.configured = False
    res = client.get("/api/pco/schedule?refresh=1")
    assert res.status_code == 200
    assert res.json()["cache"]["source"] == "cache"


def test_own_track_in_key_marks_the_song(tmp_path):
    moved = {"id": "s1", "kind": "transposed", "target_key": "C", "checks": [], "title": "Mine → C",
             "path": "x.wav", "profile": [0.0] * 12}
    app = FastAPI()
    app.include_router(pco_flow.make_router(
        tmp_path, lambda: [], FakeClient, sources=lambda plan, item: [moved] if item == "i2" else []))
    song = _plan(TestClient(app))["Silent Night"]
    assert song["state"] == "own_track"
    assert song["sources"][0]["in_key"] is True
    assert "path" not in song["sources"][0] and "profile" not in song["sources"][0]
