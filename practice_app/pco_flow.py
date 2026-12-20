"""Planning Center flow for the Practice Pack web app.

Routes under ``/api/pco`` and ``/api/prefs``:

- ``GET  /api/pco/schedule``                 upcoming services you're scheduled for
- ``GET  /api/pco/plans/{st_id}/{plan_id}``  setlist + keys + practice-track audit,
                                             your track choice and your local mix per song
- ``PUT  /api/pco/choices/{plan_id}/{item_id}``  body ``{"choice": "<attachment_id>" | "none" | null}``
- ``GET/PUT /api/prefs``                     "My mix" preferences

Planning Center is read with the credentials in ``PCO-API.txt`` (see
``ableton_mcp.pco``). Everything here is metadata: church audio is never
downloaded or streamed by the app (most of it is stream-only); the user
listens in Planning Center itself. Choices and preferences are stored
locally in ``practice_app/data/`` and never written back to Planning Center.
"""
from __future__ import annotations

import datetime
import json
import re
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from ableton_mcp.pco import NOT_CONFIGURED_HELP, PCOClient, PCOError, PCONotConfigured
from ableton_mcp.practice_audit import audit_setlist, parse_key

INSTRUMENTS = {
    # label shown in the UI -> stem name produced by htdemucs_6s
    "Electric Guitar": "guitar",
    "Acoustic Guitar": "guitar",
    "Bass": "bass",
    "Drums": "drums",
    "Keys": "piano",
}
MIX_TYPES = ("full", "boost", "minus", "solo")
DEFAULT_PREFS = {"instrument": None, "mix": "boost", "vocals": False, "boost_db": 6}
CACHE_TTL_SEC = 300


class JsonStore:
    """A small JSON file holding one dict."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class PcoDiskCache:
    """Last successful Planning Center response per key, so the Services page
    still opens when you're offline.

    Only metadata is kept — setlists, keys and attachment descriptions, the
    same things the page shows. Church audio is never fetched or stored here.
    """

    def __init__(self, directory: Path):
        self.dir = directory

    def _path(self, key: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
        return self.dir / f"{safe}.json"

    def load(self, key: str) -> dict[str, Any] | None:
        try:
            return json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, key: str, value: Any, fetched_at: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetched_at": fetched_at, "value": value}), encoding="utf-8")
        tmp.replace(path)


def validate_prefs(body: dict[str, Any]) -> dict[str, Any]:
    prefs = {**DEFAULT_PREFS, **{k: v for k, v in body.items() if k in DEFAULT_PREFS}}
    if prefs["instrument"] is not None and prefs["instrument"] not in INSTRUMENTS:
        raise ValueError(f"instrument must be one of {sorted(INSTRUMENTS)}")
    if prefs["mix"] not in MIX_TYPES:
        raise ValueError(f"mix must be one of {list(MIX_TYPES)}")
    if not isinstance(prefs["vocals"], bool):
        raise ValueError("vocals must be true or false")
    if prefs["boost_db"] not in (3, 6, 9):
        raise ValueError("boost_db must be 3, 6 or 9")
    return prefs


def _norm_title(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _same_key(a: str | None, b: str | None) -> bool:
    ka, kb = parse_key(a), parse_key(b)
    return bool(ka and kb and ka[0] == kb[0])


def find_local_song(songs: list[dict[str, Any]], title: str, key: str | None) -> dict[str, Any] | None:
    """The practice-pack song with this title: one in this key first, then
    one whose key wasn't recorded. Packs in another key are skipped."""
    same_title = [s for s in songs if _norm_title(s.get("title")) == _norm_title(title)]
    for song in same_title:
        if _same_key(song.get("target_key"), key):
            return song
    for song in same_title:
        if parse_key(song.get("target_key")) is None:
            return song
    return None


def my_mix_track(song: dict[str, Any], prefs: dict[str, Any]) -> str | None:
    """Which existing practice-pack file matches the preferences, if any.

    Practice packs hold full_mix / no_vocals / <stem>_boost_(no|with)_vocals;
    packs from Make my mix add <stem>_(minus|solo)_(no|with)_vocals for your
    instrument and record the boost level they were mixed at.
    """
    tracks = song.get("tracks") or {}
    stem = INSTRUMENTS.get(prefs.get("instrument") or "")
    vox = "with_vocals" if prefs.get("vocals") else "no_vocals"
    mix = prefs.get("mix")
    if mix == "full":
        return tracks.get("full_mix") if prefs.get("vocals") else tracks.get("no_vocals")
    if not stem:
        return None
    if mix == "boost":
        made_at = song.get("boost_db")
        if made_at is not None and float(made_at) != float(prefs.get("boost_db") or 6):
            return None  # mixed at another boost level — remix to match
        return tracks.get(f"{stem}_{vox}")
    if mix in ("minus", "solo"):
        return tracks.get(f"{stem}_{mix}_{vox}")
    return None


def song_state(audit: dict[str, Any], choice: str | None, local_track: str | None,
               own_track: bool = False) -> str:
    """One status per song for the setlist table.

    ready      your mix exists on disk
    own_track  you have your own track in the service key (downloaded,
               uploaded or transposed); your mix isn't made yet
    chosen     you picked a church track; your mix isn't made yet
    choose     the church uploaded a usable full mix (or medley) — pick one
    needs_track nothing usable uploaded, or you said none of them work
    """
    if local_track:
        return "ready"
    if own_track:
        return "own_track"
    if choice == "none":
        return "needs_track"
    if choice:
        return "chosen"
    if audit["grade"] in ("UNVERIFIED", "USABLE"):
        return "choose"
    return "needs_track"


def build_plan_view(
    setlist: dict[str, Any],
    attachments: list[dict[str, Any]],
    choices: dict[str, Any],
    local_songs: list[dict[str, Any]],
    prefs: dict[str, Any],
    sources: Callable[[str, str], list[dict[str, Any]]] = lambda plan_id, item_id: [],
) -> dict[str, Any]:
    from track_jobs import public_source

    audit = audit_setlist(setlist, attachments)
    by_position = {s["position"]: s for s in audit["songs"]}
    plan_id = str(setlist.get("plan_id"))
    songs = []
    for song in setlist.get("songs", []):
        song_audit = by_position[song.get("position")]
        choice = choices.get(f"{plan_id}/{song.get('item_id')}")
        file_ids = {f["attachment_id"] for f in song_audit["files"]}
        if choice not in (None, "none") and choice not in file_ids:
            choice = None  # the church removed the file you'd picked
        local = find_local_song(local_songs, song.get("title"), song.get("key"))
        # Only a pack known to be in the service key counts as ready.
        key_ok = bool(local) and _same_key(local.get("target_key"), song.get("key"))
        local_track = my_mix_track(local, prefs) if key_ok else None
        own = [public_source(s, song) for s in sources(plan_id, str(song.get("item_id")))]
        songs.append({
            **song,
            "audit": song_audit,
            "choice": choice,
            "sources": own,
            "local": (
                {"setlist_id": local["setlist_id"], "song_id": local["id"], "key": local.get("target_key"),
                 "key_ok": key_ok, "track": local_track, "tracks": sorted(local.get("tracks") or {})}
                if local else None
            ),
            "state": song_state(song_audit, choice, local_track, any(s["in_key"] for s in own)),
        })
    counts: dict[str, int] = {}
    for s in songs:
        counts[s["state"]] = counts.get(s["state"], 0) + 1
    return {
        "plan_id": plan_id,
        "service_type_id": str(setlist.get("service_type_id")),
        "title": setlist.get("title"),
        "date": setlist.get("date"),
        "planning_center_url": f"https://services.planningcenteronline.com/plans/{plan_id}",
        "counts": counts,
        "songs": songs,
    }


def make_router(
    data_dir: Path,
    scan_local_songs: Callable[[], list[dict[str, Any]]],
    client_factory: Callable[[], PCOClient] = PCOClient,
    sources: Callable[[str, str], list[dict[str, Any]]] = lambda plan_id, item_id: [],
) -> APIRouter:
    """Routes for the Planning Center flow.

    ``scan_local_songs`` returns every practice-pack song (the server's
    ``_scan_song`` dicts, each with its ``setlist_id``).
    """
    router = APIRouter()
    prefs_store = JsonStore(data_dir / "prefs.json")
    choices_store = JsonStore(data_dir / "pco_choices.json")
    disk = PcoDiskCache(data_dir / "pco_cache")
    cache: dict[str, tuple[float, Any, str]] = {}

    async def cached(key: str, refresh: bool, fetch: Callable[[], Any],
                     configured: bool) -> tuple[Any, dict[str, Any]]:
        """Return ``(value, meta)``. Serves the on-disk copy when Planning
        Center can't be reached, so the page keeps working offline.

        ``meta`` is ``{"source": "live"|"cache", "fetched_at": iso}``; a
        ``"cache"`` source means the data is from the last successful sync.
        """
        hit = cache.get(key)
        if hit and not refresh and time.monotonic() - hit[0] < CACHE_TTL_SEC:
            return hit[1], {"source": "live", "fetched_at": hit[2]}
        if configured:
            try:
                value = await fetch()
            except PCOError:
                stored = disk.load(key)
                if stored is None:
                    raise
                return stored["value"], {"source": "cache", "fetched_at": stored.get("fetched_at")}
            at = _now_iso()
            cache[key] = (time.monotonic(), value, at)
            disk.save(key, value, at)
            return value, {"source": "live", "fetched_at": at}
        stored = disk.load(key)
        if stored is None:
            raise PCONotConfigured(NOT_CONFIGURED_HELP)
        return stored["value"], {"source": "cache", "fetched_at": stored.get("fetched_at")}

    def pco_error(exc: PCOError) -> HTTPException:
        if isinstance(exc, PCONotConfigured):
            return HTTPException(503, {"code": "not_configured", "help": NOT_CONFIGURED_HELP})
        return HTTPException(502, {"code": "pco_error", "error": str(exc)})

    @router.get("/api/prefs")
    def get_prefs():
        return {**DEFAULT_PREFS, **prefs_store.load(), "instruments": list(INSTRUMENTS)}

    @router.put("/api/prefs")
    async def put_prefs(request: Request):
        try:
            prefs = validate_prefs(await request.json())
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        prefs_store.save(prefs)
        return prefs

    @router.get("/api/pco/schedule")
    async def schedule(refresh: bool = False):
        client = client_factory()
        try:
            services, meta = await cached("schedule", refresh, client.my_schedule, client.is_configured())
        except PCOError as exc:
            raise pco_error(exc)
        return {"services": services, "cache": meta}

    @router.get("/api/pco/plans/{service_type_id}/{plan_id}")
    async def plan(service_type_id: str, plan_id: str, refresh: bool = False):
        client = client_factory()

        async def fetch():
            setlist = await client.get_setlist(service_type_id, plan_id)
            attachments = await client.list_plan_attachments(service_type_id, plan_id)
            return setlist, attachments

        try:
            value, meta = await cached(f"plan:{plan_id}", refresh, fetch, client.is_configured())
        except PCOError as exc:
            raise pco_error(exc)
        setlist, attachments = value
        prefs = {**DEFAULT_PREFS, **prefs_store.load()}
        view = build_plan_view(setlist, attachments, choices_store.load(), scan_local_songs(), prefs, sources)
        view["cache"] = meta
        return view

    @router.put("/api/pco/choices/{plan_id}/{item_id}")
    async def put_choice(plan_id: str, item_id: str, request: Request):
        choice = (await request.json()).get("choice")
        if choice is not None and not isinstance(choice, str):
            raise HTTPException(400, "choice must be an attachment id, \"none\" or null")
        choices = choices_store.load()
        key = f"{plan_id}/{item_id}"
        if choice is None:
            choices.pop(key, None)
        else:
            choices[key] = choice
        choices_store.save(choices)
        return {"ok": True, "choice": choice}

    return router
