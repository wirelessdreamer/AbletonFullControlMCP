"""Your own practice tracks for a Planning Center song: get one, move it to
the service key, and check the key against a church track.

Routes:

- ``GET  /api/tracks/search?q=``                 YouTube search (titles, channels, lengths)
- ``POST /api/tracks/{plan}/{item}/youtube``     body ``{video_id, title}``: download as WAV
- ``POST /api/tracks/{plan}/{item}/upload?filename=&title=``  raw file body
- ``POST /api/tracks/{plan}/{item}/{source}/transpose``  body ``{shift, target_key}``: Ableton
- ``POST /api/tracks/{plan}/{item}/{source}/compare``    body ``{attachment_id, service_type_id, allow_stream}``
- ``DELETE /api/tracks/{plan}/{item}/{source}``
- ``GET  /api/tracks/audio/{source}``            play your file
- ``GET  /api/jobs/{job}``                       progress of a long job

Every download, upload and transposed copy is a *source* stored in
``data/pco_sources.json`` with its file under ``sources_root``.

Transposing runs in Ableton Live (Complex Pro warp, then a real-time
bounce), so it takes as long as the song. It needs Live open on an empty
set, and Live's OSC reply port free: Claude's Ableton connection holds it
after its first use. The port is released when the job ends.

Comparing with a church track fetches that file from Planning Center once
(an "open" there), keeps only its 12-number chroma profile, and deletes the
audio. Stream-only files are fetched only when the request says
``allow_stream`` — the page asks you first.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from ableton_mcp.pco import PCOClient, PCOError
from ableton_mcp.song_flow.key_compare import (
    NAMES,
    chroma_profile,
    compare_profiles,
    estimate_key,
    shift_between,
)

YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
# YouTube needs a JavaScript runtime (and the yt-dlp-ejs solver from
# "yt-dlp[default]") or downloads fail with HTTP 403. yt-dlp only enables
# deno by default; Node.js is what this machine has.
YTDLP_BASE = {"quiet": True, "noplaylist": True, "js_runtimes": {"deno": {"path": None}, "node": {"path": None}}}
MATCH_MARGIN = 0.1  # compare_profiles margin above which a shift is trusted


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
class SourceStore:
    """Sources per song, keyed ``"<plan_id>/<item_id>"``, in one JSON file."""

    def __init__(self, path: Path):
        from pco_flow import JsonStore

        self._store = JsonStore(path)

    def list(self, plan_id: str, item_id: str) -> list[dict[str, Any]]:
        return self._store.load().get(f"{plan_id}/{item_id}", [])

    def find(self, source_id: str) -> dict[str, Any] | None:
        for sources in self._store.load().values():
            for s in sources:
                if s["id"] == source_id:
                    return s
        return None

    def put(self, plan_id: str, item_id: str, source: dict[str, Any]) -> None:
        data = self._store.load()
        sources = [s for s in data.get(f"{plan_id}/{item_id}", []) if s["id"] != source["id"]]
        data[f"{plan_id}/{item_id}"] = sources + [source]
        self._store.save(data)

    def remove(self, plan_id: str, item_id: str, source_id: str) -> dict[str, Any] | None:
        data = self._store.load()
        sources = data.get(f"{plan_id}/{item_id}", [])
        gone = next((s for s in sources if s["id"] == source_id), None)
        data[f"{plan_id}/{item_id}"] = [s for s in sources if s["id"] != source_id]
        self._store.save(data)
        return gone


def source_status(source: dict[str, Any], song: dict[str, Any]) -> dict[str, Any]:
    """Where a source stands against the service key.

    ``needed_shift`` is the move to the service key and ``basis`` says why:
    ``church`` (compared with a church track — the most reliable),
    ``transposed`` (we moved it there), ``chart`` (the key estimate agrees
    with the plan's chart key), or ``estimate`` (the key estimate alone,
    70-80 % reliable).
    """
    service_key = song.get("key")
    if source.get("kind") == "church":
        # The church's own upload, tagged for this service key and chosen by you.
        return {"needed_shift": 0, "basis": "church", "in_key": True, "verified": True}
    checks = source.get("checks") or []
    if checks:
        check = checks[-1]
        shift = check["shift"]
        return {"needed_shift": shift, "basis": "church", "in_key": shift == 0,
                "verified": shift == 0 and check["margin"] >= MATCH_MARGIN}
    if source.get("kind") == "transposed":
        shift = shift_between(source.get("target_key"), service_key)
        return {"needed_shift": shift, "basis": "transposed", "in_key": shift == 0, "verified": False}
    estimate = (source.get("key_estimate") or {}).get("key")
    chart = song.get("chart_key")
    # The plan's chart key is the church's chart, not always the recording's
    # key, so it only backs up an estimate that already agrees with it.
    basis = "chart" if chart and shift_between(estimate, chart) == 0 else "estimate"
    shift = shift_between(estimate, service_key)
    return {"needed_shift": shift, "basis": basis, "in_key": shift == 0, "verified": False}


def public_source(source: dict[str, Any], song: dict[str, Any]) -> dict[str, Any]:
    """A source for the page: no profile numbers or disk paths, plus its status."""
    out = {k: v for k, v in source.items() if k not in ("profile", "path")}
    return {**out, **source_status(source, song)}


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
class Jobs:
    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}

    def start(self, kind: str, work: Callable[[Callable[[str], None]], Awaitable[Any]]) -> dict[str, Any]:
        job = {"id": uuid.uuid4().hex[:12], "kind": kind, "state": "running", "message": "Starting…",
               "result": None, "error": None, "started": time.time()}
        self._jobs[job["id"]] = job

        def progress(message: str) -> None:
            job["message"] = message

        async def run() -> None:
            try:
                job["result"] = await work(progress)
                job["state"] = "done"
                job["message"] = "Done"
            except JobError as exc:
                job["state"], job["error"] = "failed", str(exc)
            except Exception as exc:  # noqa: BLE001 — shown to the user
                job["state"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"

        job["task"] = asyncio.get_running_loop().create_task(run())
        return self.public(job)

    def get(self, job_id: str) -> dict[str, Any] | None:
        job = self._jobs.get(job_id)
        return self.public(job) if job else None

    @staticmethod
    def public(job: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in job.items() if k != "task"}


class JobError(RuntimeError):
    """A failure with a message meant for the user."""


# ---------------------------------------------------------------------------
# Audio helpers (blocking — run in a thread)
# ---------------------------------------------------------------------------
def safe_name(text: str, limit: int = 80) -> str:
    return re.sub(r"[^\w\-. ()&',]+", "_", text or "track").strip(" ._")[:limit] or "track"


def youtube_search(query: str, limit: int = 8) -> list[dict[str, Any]]:
    import yt_dlp

    opts = {**YTDLP_BASE, "extract_flat": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    return [
        {"video_id": e.get("id"), "title": e.get("title"), "channel": e.get("channel") or e.get("uploader"),
         "duration_sec": e.get("duration"), "views": e.get("view_count"),
         "url": f"https://www.youtube.com/watch?v={e.get('id')}"}
        for e in info.get("entries") or [] if e.get("id")
    ]


def youtube_download(video_id: str, out_dir: Path, progress: Callable[[str], None]) -> Path:
    import yt_dlp

    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "downloading" and d.get("total_bytes"):
            progress(f"Downloading… {100 * d.get('downloaded_bytes', 0) // d['total_bytes']}%")
        elif d.get("status") == "finished":
            progress("Converting to WAV…")

    opts = {
        **YTDLP_BASE, "format": "bestaudio/best",
        "outtmpl": str(out_dir / "%(title).80s [%(id)s].%(ext)s"),
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
        "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
        return Path(ydl.prepare_filename(info)).with_suffix(".wav")


def to_wav(src: Path) -> Path:
    """Convert any audio file to 44.1 kHz WAV next to it; removes the original."""
    if src.suffix.lower() == ".wav":
        return src
    out = src.with_suffix(".wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ar", "44100", str(out)],
                   check=True, stdin=subprocess.DEVNULL)
    src.unlink()
    return out


def duration_sec(path: Path) -> float:
    import soundfile

    return float(soundfile.info(str(path)).duration)


def analyze(path: Path) -> dict[str, Any]:
    profile = chroma_profile(str(path))
    return {"profile": profile, "key_estimate": estimate_key(profile), "duration_sec": round(duration_sec(path), 1)}


# ---------------------------------------------------------------------------
# Ableton
# ---------------------------------------------------------------------------
_live_lock = asyncio.Lock()


LIVE_STAGING = "Practice Pack staging"  # folder under User Library/Samples that Live's browser can load from


async def _load_into_session(src: Path, progress: Callable[[str], None]) -> tuple[int, Path]:
    """Put ``src`` in slot 1 of a new audio track; return (track index, staged copy).

    Live 11 can't load audio onto the Arrangement from a script, but its
    browser can load a file from the User Library into a Session slot.
    """
    from ableton_mcp.bridge_client import get_bridge_client
    from ableton_mcp.scripts.live_paths import user_library
    from ableton_mcp.song_flow.load_to_arrangement import _create_audio_track, _delete_track

    folder = user_library() / "Samples" / LIVE_STAGING
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("pp-*"):  # copies (and Live's .asd files) still held open last time
        old.unlink(missing_ok=True)
    name = f"pp-{uuid.uuid4().hex[:8]}.wav"
    staged = folder / name
    await asyncio.to_thread(shutil.copyfile, src, staged)
    bridge = get_bridge_client()
    browser_path = f"user_library/Samples/{LIVE_STAGING}/{name}"
    for _ in range(30):  # Live's browser notices new files within a few seconds
        try:
            listing = await bridge.call("browser.list_at_path", path=f"user_library/Samples/{LIVE_STAGING}")
            if any(c.get("name") == name for c in listing.get("children", [])):
                break
        except Exception:
            pass
        await asyncio.sleep(1)
    else:
        raise JobError("Live's browser didn't pick up the file. Check that Live's User Library is in "
                       f"its usual place ({user_library()}).")
    track = await _create_audio_track("Practice Pack transpose")
    try:
        await bridge.call("browser.load_sample", path=browser_path, track_index=track, clip_index=0)
        for _ in range(20):
            slots = await bridge.call("clip.list_session_clip_slots", track_index=track)
            if not slots["slots"][0]["is_empty"]:
                return track, staged
            await asyncio.sleep(0.5)
        raise JobError("Live didn't load the file into the new track.")
    except BaseException:
        await _delete_track(track)
        raise


async def transpose_in_live(src: Path, out: Path, shift: int, progress: Callable[[str], None]) -> Path:
    """Move ``src`` by ``shift`` semitones with Live's Complex Pro warp.

    Uses the Session-clip route (``transpose_session_clip``): only the one
    clip we load is shifted and fired, so other tracks are never touched,
    but they must be silent — hence the empty-set check.
    """
    from ableton_mcp import osc_client
    from ableton_mcp.osc_client import AbletonOSCAddressInUse, get_client
    from ableton_mcp.song_flow.load_to_arrangement import _delete_track
    from ableton_mcp.song_flow.transpose import (
        _arrangement_clip_count,
        _list_session_clip_slot_indices,
        _num_tracks,
        transpose_session_clip,
    )

    if _live_lock.locked():
        progress("Waiting for another transpose to finish…")
    async with _live_lock:
        try:
            progress("Connecting to Ableton Live…")
            try:
                client = await get_client()
            except AbletonOSCAddressInUse:
                raise JobError("Ableton is busy: Claude's Ableton connection is using it. "
                               "Finish or close that Claude session, then try again.")
            if not await client.ping():
                raise JobError("Ableton Live isn't answering. Open Live (with AbletonOSC enabled) and try again.")
            for t in range(await _num_tracks()):
                if await _arrangement_clip_count(t) or await _list_session_clip_slot_indices(t):
                    raise JobError("The open Live set has clips in it. They would play into the recording, so "
                                   "open an empty set first (File → New Live Set), then try again.")
            progress("Loading the track into Live…")
            track, staged = await _load_into_session(src, progress)
            try:
                progress("Transposing and recording in Live — this takes as long as the song…")
                result = await transpose_session_clip(
                    track, 0, NAMES[shift % 12], source_key="C",
                    direction="up" if shift > 0 else "down",
                    output_path=out, duration_sec=duration_sec(src),
                )
            finally:
                await _delete_track(track)
                try:
                    staged.unlink()
                except OSError:
                    pass  # Live may still hold it; removed next time
            if result.get("status") != "ok":
                raise JobError(f"Transposing failed ({result.get('stage')}): {result.get('error')}")
            return Path(result.get("output_path") or out)
        finally:
            # Give the reply port back so Claude's Ableton tools can use it.
            if osc_client._singleton is not None:
                await osc_client._singleton.stop()
                osc_client._singleton = None


async def download_attachment(client: PCOClient, attachment_id: str, path: Path) -> Path:
    """Fetch one church file from Planning Center to ``path``."""
    url = await client.open_attachment(attachment_id)
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as http:
        async with http.stream("GET", url) as resp:
            resp.raise_for_status()
            with path.open("wb") as f:
                async for chunk in resp.aiter_bytes():
                    f.write(chunk)
    return path


async def church_profile(client: PCOClient, attachment_id: str, filename: str) -> list[float]:
    """Fetch one church file into a temp folder, keep its chroma profile, delete the audio."""
    with tempfile.TemporaryDirectory() as tmp:
        path = await download_attachment(client, attachment_id, Path(tmp) / f"church{Path(filename).suffix or '.mp3'}")
        return await asyncio.to_thread(chroma_profile, str(path))


def check_length(src: Path, out: Path) -> None:
    """A warp at the wrong tempo changes the length — catch that."""
    a, b = duration_sec(src), duration_sec(out)
    if abs(b - a) > max(3.0, 0.01 * a):
        raise JobError(f"The transposed track is {b:.0f} s long but the original is {a:.0f} s, so Live "
                       "changed its speed (the set tempo didn't match the song). Nothing was saved.")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def make_track_router(
    store: SourceStore,
    data_dir: Path,
    sources_root: Path,
    client_factory: Callable[[], PCOClient] = PCOClient,
    transposer: Callable[..., Awaitable[Path]] = transpose_in_live,
    pack_root: Path | None = None,
    pack_builder: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> APIRouter:
    from my_mix import add_to_setlist, build_pack
    from pco_flow import DEFAULT_PREFS, INSTRUMENTS, JsonStore

    router = APIRouter()
    jobs = Jobs()
    church_profiles = JsonStore(data_dir / "church_profiles.json")
    prefs_store = JsonStore(data_dir / "prefs.json")
    pack_builder = pack_builder or build_pack

    def song_dir(plan_id: str, item_id: str, title: str) -> Path:
        return sources_root / f"{safe_name(title, 60)} ({plan_id}-{item_id})"

    def require(plan_id: str, item_id: str, source_id: str) -> dict[str, Any]:
        source = next((s for s in store.list(plan_id, item_id) if s["id"] == source_id), None)
        if not source:
            raise HTTPException(404, "track not found")
        return source

    async def add_source(plan_id: str, item_id: str, path: Path, progress, **fields) -> dict[str, Any]:
        progress("Finding the key…")
        info = await asyncio.to_thread(analyze, path)
        source = {"id": uuid.uuid4().hex[:10], "path": str(path), "filename": path.name,
                  "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "checks": [], **info, **fields}
        store.put(plan_id, item_id, source)
        return {"source_id": source["id"]}

    @router.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "job not found")
        return job

    @router.get("/api/tracks/search")
    async def search(q: str):
        if not q.strip():
            return {"results": []}
        try:
            return {"results": await asyncio.to_thread(youtube_search, q.strip())}
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"YouTube search failed: {exc}")

    @router.post("/api/tracks/{plan_id}/{item_id}/youtube")
    async def from_youtube(plan_id: str, item_id: str, request: Request):
        body = await request.json()
        video_id = body.get("video_id") or ""
        if not YOUTUBE_ID.match(video_id):
            raise HTTPException(400, "video_id must be a YouTube video id")
        out_dir = song_dir(plan_id, item_id, body.get("song_title") or "song")

        async def work(progress):
            path = await asyncio.to_thread(youtube_download, video_id, out_dir, progress)
            return await add_source(plan_id, item_id, path, progress, kind="youtube",
                                    title=body.get("title") or path.stem, channel=body.get("channel"),
                                    origin_url=f"https://www.youtube.com/watch?v={video_id}")

        return jobs.start("youtube", work)

    @router.post("/api/tracks/{plan_id}/{item_id}/upload")
    async def upload(plan_id: str, item_id: str, filename: str, request: Request, song_title: str = "song"):
        name = safe_name(Path(filename).name, 100)
        if Path(name).suffix.lower() not in {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".aif", ".aiff"}:
            raise HTTPException(400, "upload an audio file (wav, mp3, m4a, flac, ogg, aiff)")
        out_dir = song_dir(plan_id, item_id, song_title)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / name
        with dest.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)

        async def work(progress):
            progress("Converting to WAV…")
            path = await asyncio.to_thread(to_wav, dest)
            return await add_source(plan_id, item_id, path, progress, kind="upload", title=Path(filename).stem)

        return jobs.start("upload", work)

    @router.post("/api/tracks/{plan_id}/{item_id}/{source_id}/transpose")
    async def transpose(plan_id: str, item_id: str, source_id: str, request: Request):
        body = await request.json()
        shift, target_key = body.get("shift"), body.get("target_key")
        if not isinstance(shift, int) or not -11 <= shift <= 11 or shift == 0:
            raise HTTPException(400, "shift must be a non-zero whole number of semitones (-11..11)")
        source = require(plan_id, item_id, source_id)
        src = Path(source["path"])
        out = src.with_name(f"{safe_name(src.stem, 70)} - to {target_key or shift} ({shift:+d}).wav")

        async def work(progress):
            path = await transposer(src, out, shift, progress)
            try:
                await asyncio.to_thread(check_length, src, path)
            except JobError:
                path.unlink(missing_ok=True)
                raise
            return await add_source(plan_id, item_id, path, progress, kind="transposed", parent_id=source_id,
                                    title=f"{source['title']} → {target_key}", shift=shift, target_key=target_key,
                                    channel=source.get("channel"), origin_url=source.get("origin_url"))

        return jobs.start("transpose", work)

    @router.post("/api/tracks/{plan_id}/{item_id}/{source_id}/compare")
    async def compare(plan_id: str, item_id: str, source_id: str, request: Request):
        body = await request.json()
        attachment_id = str(body.get("attachment_id") or "")
        source = require(plan_id, item_id, source_id)
        cached = church_profiles.load().get(attachment_id)
        client = client_factory()
        att = None
        if not cached:
            try:
                atts = await client.list_plan_attachments(str(body.get("service_type_id")), plan_id)
            except PCOError as exc:
                raise HTTPException(502, str(exc))
            att = next((a for a in atts if a["attachment_id"] == attachment_id), None)
            if not att:
                raise HTTPException(404, "that church file isn't on this plan")
            if not att["downloadable"] and not body.get("allow_stream"):
                raise HTTPException(409, "stream-only file: confirm before it's streamed")

        async def work(progress):
            church = cached
            if not church:
                progress("Fetching the church track from Planning Center…")
                profile = await church_profile(client, attachment_id, att["filename"])
                church = {"profile": profile, "key_estimate": estimate_key(profile), "filename": att["filename"]}
                church_profiles.save({**church_profiles.load(), attachment_id: church})
            progress("Comparing keys…")
            result = compare_profiles(source["profile"], church["profile"])
            check = {"attachment_id": attachment_id, "filename": church["filename"],
                     "church_key_estimate": church["key_estimate"]["key"], **result}
            fresh = require(plan_id, item_id, source_id)
            fresh["checks"] = [c for c in fresh.get("checks", []) if c["attachment_id"] != attachment_id] + [check]
            store.put(plan_id, item_id, fresh)
            return check

        return jobs.start("compare", work)

    @router.post("/api/tracks/{plan_id}/{item_id}/church")
    async def use_church_track(plan_id: str, item_id: str, request: Request):
        """Copy a downloadable church upload into your tracks (never a stream-only one)."""
        body = await request.json()
        attachment_id = str(body.get("attachment_id") or "")
        if any(s.get("attachment_id") == attachment_id for s in store.list(plan_id, item_id)):
            raise HTTPException(409, "that church track is already in your tracks")
        client = client_factory()
        try:
            atts = await client.list_plan_attachments(str(body.get("service_type_id")), plan_id)
        except PCOError as exc:
            raise HTTPException(502, str(exc))
        att = next((a for a in atts if a["attachment_id"] == attachment_id), None)
        if not att:
            raise HTTPException(404, "that church file isn't on this plan")
        if not att["downloadable"]:
            raise HTTPException(409, "Planning Center marks this file stream-only, so it can't be downloaded")
        folder = song_dir(plan_id, item_id, str(body.get("song_title") or "song"))

        async def work(progress):
            progress("Downloading the church track from Planning Center…")
            folder.mkdir(parents=True, exist_ok=True)
            name = safe_name(Path(att["filename"]).stem, 70)
            raw = await download_attachment(client, attachment_id, folder / f"{name} [church]{Path(att['filename']).suffix or '.mp3'}")
            path = await asyncio.to_thread(to_wav, raw)
            return await add_source(plan_id, item_id, path, progress, kind="church", title=att["filename"],
                                    attachment_id=attachment_id, target_key=body.get("key"))

        return jobs.start("church", work)

    @router.post("/api/tracks/{plan_id}/{item_id}/{source_id}/mymix")
    async def make_my_mix(plan_id: str, item_id: str, source_id: str, request: Request):
        """Split the track into parts and write your practice pack for this service."""
        if pack_root is None:
            raise HTTPException(503, "no practice-pack folder configured")
        body = await request.json()
        key = str(body.get("key") or "")
        if not re.fullmatch(r"[A-G][#b]?m?", key):
            raise HTTPException(400, "key must look like C, F#, Bb or Am")
        source = require(plan_id, item_id, source_id)
        if not source_status(source, {"key": key})["in_key"]:
            raise HTTPException(409, f"this track isn't in {key} yet — move it there first")
        prefs = {**DEFAULT_PREFS, **prefs_store.load()}
        part = INSTRUMENTS.get(prefs.get("instrument") or "")
        title = str(body.get("title") or source["title"])
        date = str(body.get("date") or "")[:10]
        setlist_name = safe_name(f"{date} {body.get('service') or 'Service'}".strip(), 80)
        song_id = f"{safe_name(title, 70)} - {key}"
        folder = pack_root / setlist_name / song_id
        meta = {"title": title, "artist": body.get("artist"), "target_key": key,
                "source_key": (source.get("key_estimate") or {}).get("key"), "shift_semitones": source.get("shift"),
                "youtube_url": source.get("origin_url"), "tempo_bpm": body.get("tempo_bpm"),
                "notes": f"Made by Make my mix from “{source['title']}”.",
                "pco": {"plan_id": plan_id, "item_id": item_id, "source_id": source_id}}

        async def work(progress):
            result = await pack_builder(Path(source["path"]), folder, part=part,
                                        boost_db=float(prefs["boost_db"]), meta=meta, progress=progress)
            add_to_setlist(folder.parent, f"{body.get('service') or 'Service'} — {date}", date or None,
                           song_id, int(body.get("position") or 0))
            return {**result, "setlist_id": setlist_name, "song_id": song_id}

        return jobs.start("mymix", work)

    @router.delete("/api/tracks/{plan_id}/{item_id}/{source_id}")
    def delete(plan_id: str, item_id: str, source_id: str):
        source = store.remove(plan_id, item_id, source_id)
        if not source:
            raise HTTPException(404, "track not found")
        path = Path(source["path"])
        if path.is_file() and sources_root.resolve() in path.resolve().parents:
            path.unlink()
        return {"ok": True}

    @router.get("/api/tracks/audio/{source_id}")
    def audio(source_id: str):
        source = store.find(source_id)
        if not source or not Path(source["path"]).is_file():
            raise HTTPException(404, "audio not found")
        return FileResponse(source["path"], media_type="audio/wav")

    return router

