"""Tests for PCO schedules + setlists (PCOClient.my_schedule / get_setlist and
the pco_my_schedule / pco_get_setlist tools). Network I/O is faked at _get."""

from __future__ import annotations

from typing import Any

import pytest
from mcp.server.fastmcp import FastMCP

from ableton_mcp.pco import PCOClient
from ableton_mcp.tools import pco as pco_tools


def _schedule(sid: str, date: str, st: str, plan: str, org: str, org_name: str) -> dict:
    return {
        "id": sid,
        "attributes": {
            "sort_date": f"{date}T09:00:00Z",
            "dates": date,
            "service_type_name": f"Service {st}",
            "team_name": "Band",
            "team_position_name": "Bass",
            "status": "C",
            "organization_name": org_name,
            "plan_visible_to_me": True,
        },
        "relationships": {
            "plan": {"data": {"type": "Plan", "id": plan}},
            "service_type": {"data": {"type": "ServiceType", "id": st}},
            "organization": {"data": {"type": "Organization", "id": org}},
        },
    }


def _items() -> dict:
    return {
        "data": [
            {"id": "i0", "attributes": {"item_type": "header", "title": "Pre-service"},
             "relationships": {}},
            {
                "id": "i1",
                "attributes": {"item_type": "song", "title": "Gloria - Riley",
                               "key_name": "D", "custom_arrangement_sequence_short": None},
                "relationships": {
                    "song": {"data": {"type": "Song", "id": "s1"}},
                    "arrangement": {"data": {"type": "Arrangement", "id": "a1"}},
                    "key": {"data": {"type": "Key", "id": "k1"}},
                },
            },
            {
                "id": "i2",
                "attributes": {"item_type": "song", "title": "Homecoming",
                               "key_name": "C", "custom_arrangement_sequence_short": ["V1", "C"]},
                "relationships": {
                    "song": {"data": {"type": "Song", "id": "s2"}},
                    "arrangement": {"data": {"type": "Arrangement", "id": "a2"}},
                    "key": {"data": None},
                },
            },
        ],
        "included": [
            {"type": "Song", "id": "s1", "attributes": {"title": "Gloria", "author": "A", "ccli_number": 1}},
            {"type": "Song", "id": "s2", "attributes": {"title": "Homecoming", "ccli_number": 2}},
            {"type": "Arrangement", "id": "a1",
             "attributes": {"name": "Live", "chord_chart_key": "C", "bpm": 92, "meter": "6/8",
                            "sequence_short": ["Intro", "V1", "C"]}},
            {"type": "Arrangement", "id": "a2",
             "attributes": {"name": "Studio", "chord_chart_key": "G", "bpm": 72.5, "meter": "6/8",
                            "sequence_short": ["Intro", "V1", "V2", "C"]}},
            {"type": "Key", "id": "k1", "attributes": {"starting_key": "D", "ending_key": "E"}},
        ],
    }


def _fake(schedules: list[dict]) -> Any:
    calls: list[str] = []

    async def fake_get(self: PCOClient, path: str, params: dict | None = None) -> dict:
        calls.append(path)
        if path == "":
            return {"data": {"type": "Organization", "id": "org1"}}
        if path == "me":
            return {"data": {"type": "Person", "id": "p1"}}
        if path == "people/p1/schedules":
            return {"data": schedules, "links": {}}
        if path.endswith("/items"):
            assert params and params.get("include") == "song,arrangement,key"
            return _items()
        if path.startswith("service_types/"):
            return {"data": {"attributes": {"title": "Christmas Eve", "dates": "December 24, 2026",
                                            "sort_date": "2026-12-24T13:00:00Z"}}}
        raise AssertionError(f"unexpected PCO GET {path!r}")

    fake_get.calls = calls  # type: ignore[attr-defined]
    return fake_get


SCHEDULES = [
    _schedule("x", "2027-01-24", "st9", "pl9", "org2", "Other Church"),
    _schedule("a", "2026-12-24", "st1", "pl1", "org1", "Home Church"),
]


async def test_my_schedule_sorted_and_flags_other_org(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PCOClient, "_get", _fake(SCHEDULES))
    services = await PCOClient(app_id="a", secret="s").my_schedule()
    assert [s["date"] for s in services] == ["2026-12-24", "2027-01-24"]
    assert services[0]["setlist_available"] is True
    assert services[0]["plan_id"] == "pl1" and services[0]["service_type_id"] == "st1"
    assert services[1]["setlist_available"] is False


async def test_get_setlist_songs_keys_and_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PCOClient, "_get", _fake(SCHEDULES))
    setlist = await PCOClient(app_id="a", secret="s").get_setlist("st1", "pl1")
    assert setlist["title"] == "Christmas Eve" and setlist["date"] == "2026-12-24"
    first, second = setlist["songs"]
    assert (first["position"], first["title"], first["item_title"]) == (1, "Gloria", "Gloria - Riley")
    # Service key wins over the arrangement's chart key.
    assert (first["key"], first["ending_key"], first["chart_key"]) == ("D", "E", "C")
    assert first["sequence"] == ["Intro", "V1", "C"]
    # Custom per-service sequence overrides the arrangement's.
    assert second["key"] == "C" and second["sequence"] == ["V1", "C"]
    assert second["ending_key"] is None


async def _invoke(mcp: FastMCP, name: str, **args: Any) -> Any:
    result = await mcp.call_tool(name, args)
    if hasattr(result, "structuredContent") and result.structuredContent is not None:
        return result.structuredContent
    if isinstance(result, tuple) and len(result) == 2:
        return result[1]
    return result


@pytest.fixture
def mcp(monkeypatch: pytest.MonkeyPatch) -> FastMCP:
    monkeypatch.setenv("PCO_APP_ID", "a")
    monkeypatch.setenv("PCO_SECRET", "s")
    server = FastMCP("test")
    pco_tools.register(server)
    return server


async def test_tool_defaults_to_next_readable_service(
    mcp: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake(SCHEDULES)
    monkeypatch.setattr(PCOClient, "_get", fake)
    out = await _invoke(mcp, "pco_get_setlist")
    assert out["status"] == "ok"
    assert "service_types/st1/plans/pl1/items" in fake.calls


async def test_tool_other_org_date_is_unavailable(
    mcp: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PCOClient, "_get", _fake(SCHEDULES))
    out = await _invoke(mcp, "pco_get_setlist", date="2027-01-24")
    assert out["status"] == "unavailable"
    assert "Other Church" in out["error"]


async def test_tool_unknown_date(mcp: FastMCP, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PCOClient, "_get", _fake(SCHEDULES))
    out = await _invoke(mcp, "pco_get_setlist", date="2026-12-31")
    assert out["status"] == "not_found"


async def test_tool_explicit_plan_skips_schedule(
    mcp: FastMCP, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _fake(SCHEDULES)
    monkeypatch.setattr(PCOClient, "_get", fake)
    out = await _invoke(mcp, "pco_get_setlist", plan_id="pl5", service_type_id="st5")
    assert out["status"] == "ok"
    assert "people/p1/schedules" not in fake.calls


async def test_tool_plan_id_needs_service_type(mcp: FastMCP) -> None:
    out = await _invoke(mcp, "pco_get_setlist", plan_id="pl5")
    assert out["status"] == "error"
