"""Tests for the metadata-only practice-track audit (ableton_mcp.practice_audit)
and the pco_audit_practice_tracks tool. Filenames are real church uploads."""

from __future__ import annotations

from typing import Any

import pytest
from mcp.server.fastmcp import FastMCP

from ableton_mcp.pco import PCOClient
from ableton_mcp.practice_audit import (
    attachments_for_song,
    audit_setlist,
    audit_song,
    parse_filename,
    parse_key,
)
from ableton_mcp.tools import pco as pco_tools


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Homecoming - C - Keys Mix (Shortened Track).mp3",
         {"key": "C", "mix": "Keys", "shortened": True}),
        ("O Come Emmanuel (The Lord is With Me) - EG Mix - Bbm.mp3", {"key": "Bbm", "mix": "EG"}),
        ("Homecoming - 638 Version - C.mp3", {"key": "C", "version_sec": 398}),
        ("I Know a Name - C (543 Version).mp3", {"key": "C", "version_sec": 343}),
        ("I Got Saved -> I Know a Name Transition - C.mp3", {"key": "C", "medley": True}),
        ("Worthy of My Song 042124.wav", {"key": None, "date": "2024-04-21"}),
        ("Angels We Have Heard on High - For King and Country-C.mp3", {"key": "C", "mix": None}),
        ("Gloria -> King of Kings - Christmas Eve 2026 - D.mp3", {"key": "D", "medley": True}),
        ("Homecoming - Bethel Music.mp3", {"key": None, "mix": None}),
        ("Song - Electric Guitar Mix - F#m.mp3", {"key": "F#m", "mix": "Electric Guitar"}),
        ("Song - Full Mix - G.mp3", {"key": "G", "mix": None}),
    ],
)
def test_parse_filename(name: str, expected: dict[str, Any]) -> None:
    got = parse_filename(name)
    for k, v in expected.items():
        assert got[k] == v, (k, got)


def test_parse_key_enharmonic_and_mode() -> None:
    assert parse_key("Bbm") == (10, True)
    assert parse_key("A#m") == (10, True)
    assert parse_key("C") == (0, False)
    assert parse_key("H") is None


SONG = {"position": 1, "title": "Homecoming", "key": "C", "chart_key": "G",
        "plan_length_sec": 343, "item_id": "i1", "song_id": "s1",
        "arrangement_id": "a1", "key_id": "k1"}


def _att(aid: str, filename: str, scope: str = "Key", size_mb: float = 10.0,
         pco_type: str = "AttachmentS3", content_type: str | None = "audio/mpeg",
         downloadable: bool = False) -> dict[str, Any]:
    owner = {"Key": "k1", "Arrangement": "a1", "Song": "s1", "Item": "i1"}[scope]
    return {"attachment_id": aid, "filename": filename, "pco_type": pco_type,
            "content_type": content_type, "file_size": int(size_mb * 1e6),
            "downloadable": downloadable, "streamable": True,
            "attachable_type": scope, "attachable_id": owner}


def test_full_mix_candidate_with_duplicate_and_up_mixes() -> None:
    out = audit_song(SONG, [
        _att("1", "Homecoming - C - (Shortened Track).mp3", size_mb=12.4),
        _att("2", "Homecoming - C - (Shortened Track)-C.mp3", size_mb=5.0),
        _att("3", "Homecoming - C - Keys Mix (Shortened Track).mp3"),
        _att("4", "Homecoming - C - Bass Mix (Shortened Track).mp3"),
        _att("5", "Homecoming - Bethel Music.mp3", scope="Arrangement", size_mb=15.0),
        _att("6", "Homecoming - SongSelect Chart in C.pdf", content_type="application/pdf"),
    ])
    assert out["grade"] == "UNVERIFIED" and out["status"] == "full_mix_candidate"
    assert out["recommended"]["attachment_id"] == "1"
    dup = next(f for f in out["files"] if f["attachment_id"] == "2")
    assert dup["duplicate_of"] == "1"
    assert "up_mixes:Bass,Keys" in out["reasons"]
    orig = next(f for f in out["files"] if f["attachment_id"] == "5")
    assert orig["role"] == "original_reference"  # chart key G != service key C
    assert all(f["role"] != "not_audio" for f in out["files"])  # pdf dropped
    assert "stream_only" in out["recommended"]["reasons"]


def test_up_mixes_only_recommends_averaging() -> None:
    song = {**SONG, "key": "Bbm", "chart_key": "Bbm"}
    out = audit_song(song, [
        _att("1", "O Come Emmanuel - Bass Mix.mp3"),
        _att("2", "O Come Emmanuel - EG Mix - Bbm.mp3"),
        _att("3", "O Come Emmanuel - Keys Mix.mp3"),
        _att("4", "YouTube: Red Rocks Worship - O Come", scope="Arrangement",
             pco_type="AttachmentYoutube", content_type="application/octet-stream"),
    ])
    assert (out["grade"], out["status"]) == ("BAD", "up_mixes_only")
    assert out["recovery"] == "average_up_mixes"
    assert "no_full_mix_in_key" in out["reasons"]


def test_youtube_only_is_reference_only() -> None:
    out = audit_song(SONG, [_att("1", "YouTube: The Joy", scope="Arrangement",
                                 pco_type="AttachmentYoutube", content_type=None)])
    assert (out["grade"], out["status"], out["recovery"]) == (
        "BAD", "reference_only", "transpose_original_from_link")


def test_no_audio() -> None:
    out = audit_song(SONG, [_att("1", "Silent Night - lyrics.pdf", content_type=None)])
    assert (out["grade"], out["status"], out["recovery"]) == ("BAD", "no_audio", "request_material")


def test_medley_only_is_usable() -> None:
    out = audit_song(SONG, [_att("1", "Gloria -> King of Kings - Christmas Eve 2026 - C.mp3")])
    assert (out["grade"], out["status"]) == ("USABLE", "medley_only")


def test_wrong_key_tag() -> None:
    out = audit_song(SONG, [_att("1", "Homecoming - G.mp3")])
    assert (out["grade"], out["status"]) == ("BAD", "wrong_key_only")
    assert out["recovery"] == "transpose_wrong_key_candidate"


def test_original_in_service_key_counts_as_candidate() -> None:
    song = {**SONG, "chart_key": "C"}
    out = audit_song(song, [_att("1", "Homecoming - Bethel Music.mp3", scope="Arrangement")])
    assert out["status"] == "full_mix_candidate"
    assert "original_in_service_key" in out["recommended"]["reasons"]


def test_untagged_service_file_is_candidate_and_version_length_checked() -> None:
    out = audit_song(SONG, [
        _att("1", "Worthy of My Song 042124.wav", size_mb=72.9, content_type="audio/wav"),
        _att("2", "I Know a Name - C (543 Version).mp3"),
    ])
    files = {f["attachment_id"]: f for f in out["files"]}
    assert {"no_key_tag", "dated_possibly_live"} <= set(files["1"]["reasons"])
    assert "version_matches_plan_length" in files["2"]["reasons"]
    # Key-tagged candidate is preferred over the bigger untagged one.
    assert out["recommended"]["attachment_id"] == "2"


def test_version_conflicting_with_plan_length_ranks_lower() -> None:
    out = audit_song(SONG, [
        _att("1", "Homecoming - 638 Version - C.mp3", size_mb=16.7),
        _att("2", "Homecoming - C - (Shortened Track).mp3", size_mb=12.4),
    ])
    assert "version_length_differs" in out["files"][0]["reasons"]
    assert out["recommended"]["attachment_id"] == "2"


def test_attachments_for_song_matches_all_scopes() -> None:
    atts = [_att("1", "a.mp3", scope="Key"), _att("2", "b.mp3", scope="Arrangement"),
            _att("3", "c.mp3", scope="Item"), _att("4", "d.mp3", scope="Song"),
            {**_att("5", "other.mp3"), "attachable_id": "k999"}]
    assert [a["attachment_id"] for a in attachments_for_song(SONG, atts)] == ["1", "2", "3", "4"]


def test_audit_setlist_summary() -> None:
    setlist = {"plan_id": "p", "service_type_id": "st", "title": "T", "date": "2026-12-24",
               "songs": [SONG, {**SONG, "position": 2, "key_id": "k2", "item_id": "i2",
                                "song_id": "s2", "arrangement_id": "a2"}]}
    out = audit_setlist(setlist, [_att("1", "Homecoming - C.mp3")])
    assert out["summary"] == {"songs": 2, "with_full_mix_candidate": 1, "without_full_mix": 1,
                              "by_status": {"full_mix_candidate": 1, "no_audio": 1}}


async def test_tool_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PCO_APP_ID", "a")
    monkeypatch.setenv("PCO_SECRET", "s")

    async def fake_get(self: PCOClient, path: str, params: dict | None = None) -> dict:
        if path.endswith("/all_attachments"):
            return {"data": [{
                "id": "att1",
                "attributes": {"filename": "Gloria - D.mp3", "pco_type": "AttachmentS3",
                               "content_type": "audio/mpeg", "file_size": 9_000_000,
                               "downloadable": True, "streamable": True,
                               "attachable_type": "Key"},
                "relationships": {"attachable": {"data": {"type": "Key", "id": "k1"}}},
            }], "links": {}}
        if path.endswith("/items"):
            return {"data": [{"id": "i1", "attributes": {"item_type": "song", "title": "Gloria",
                                                         "key_name": "D"},
                              "relationships": {"key": {"data": {"type": "Key", "id": "k1"}}}}],
                    "included": []}
        if path == "service_types/st/plans/p":
            return {"data": {"attributes": {"title": "Christmas Eve",
                                            "sort_date": "2026-12-24T13:00:00Z"}}}
        raise AssertionError(path)

    monkeypatch.setattr(PCOClient, "_get", fake_get)
    mcp = FastMCP("t")
    pco_tools.register(mcp)
    result = await mcp.call_tool(
        "pco_audit_practice_tracks", {"plan_id": "p", "service_type_id": "st"}
    )
    out = result.structuredContent if hasattr(result, "structuredContent") else result[1]
    song = out["audit"]["songs"][0]
    assert (song["status"], song["recommended"]["filename"]) == ("full_mix_candidate", "Gloria - D.mp3")
    assert "stream_only" not in song["recommended"]["reasons"]
