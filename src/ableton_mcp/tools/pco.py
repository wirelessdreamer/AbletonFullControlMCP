"""Planning Center Services tools: library probe, song search, chart fetch,
your schedule, service setlists (songs + keys), and a practice-track audit.

Chart-side inputs for lyric-aligned section detection (see tools/sections.py).
Requires a Planning Center Personal Access Token: put it in PCO-API.txt in
the repo root ('ClientID: ...' and 'Secret: ...' lines), or set the
PCO_APP_ID / PCO_SECRET environment variables. See ableton_mcp.pco.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from ..pco import NOT_CONFIGURED_HELP, PCOClient, PCOError, PCONotConfigured
from ..practice_audit import audit_setlist


def _err(exc: Exception) -> dict[str, Any]:
    return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


async def _resolve_plan(
    client: PCOClient,
    date: str | None,
    plan_id: str | None,
    service_type_id: str | None,
) -> dict[str, Any]:
    """Pick a plan: explicit ids, a schedule date, or the next readable service.

    Returns ``{service_type_id, plan_id}`` or an error dict carrying ``status``.
    """
    if plan_id and service_type_id:
        return {"service_type_id": str(service_type_id), "plan_id": str(plan_id)}
    if plan_id or service_type_id:
        return {"status": "error", "error": "Pass both plan_id and service_type_id, or neither."}
    services = await client.my_schedule()
    if date:
        candidates = [s for s in services if s["date"] == date]
        if not candidates:
            return {
                "status": "not_found",
                "error": f"No scheduled service on {date}.",
                "services": services,
            }
    else:
        candidates = [s for s in services if s["setlist_available"]]
        if not candidates:
            return {
                "status": "not_found",
                "error": "No upcoming scheduled service with a readable setlist.",
                "services": services,
            }
    pick = next((s for s in candidates if s["setlist_available"]), None)
    if pick is None:
        s = candidates[0]
        return {
            "status": "unavailable",
            "error": (
                f"{s['service_type_name']} on {s['date']} belongs to "
                f"{s['organization']}; this Planning Center token can't "
                "read that organization's plans."
            ),
            "service": s,
        }
    return {"service_type_id": pick["service_type_id"], "plan_id": pick["plan_id"]}


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    async def pco_library_probe(
        limit: int = 25, query: str | None = None
    ) -> dict[str, Any]:
        """Sample the Planning Center song library and report data coverage.

        Run this FIRST when setting up section detection: it reports what
        fraction of songs have arrangement sequences, per-section lyrics,
        BPM, and meter — plus `schema_notes` describing the actual sections
        endpoint shape if it differs from expectations.

        Args:
            limit: number of songs to sample (throttled ~4/sec for rate limits).
            query: optional title filter, e.g. "goodness".

        Returns `{status, sampled, coverage: {pct_with_sequence,
        pct_with_section_lyrics, pct_with_bpm, pct_with_meter,
        pct_with_chord_chart, errors}, songs: [...], schema_notes, warnings}`.
        """
        client = PCOClient()
        if not client.is_configured():
            return {"status": "not_configured", "error": NOT_CONFIGURED_HELP}
        try:
            report = await client.library_probe(limit=int(limit), query=query)
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", **report}

    @mcp.tool()
    async def pco_find_song(query: str) -> dict[str, Any]:
        """Search Planning Center songs by title.

        Returns `{status, matches: [{song_id, title, author, ccli_number,
        arrangements: [{arrangement_id, name, bpm, sequence_len,
        has_chord_chart}]}]}` — pass a song_id (and optionally an
        arrangement_id) on to pco_get_chart / sections_detect.
        """
        client = PCOClient()
        try:
            songs = await client.list_songs(query=query, limit=10)
            matches: list[dict[str, Any]] = []
            for song in songs:
                arrangements = await client.list_arrangements(song["song_id"])
                matches.append(
                    {
                        **song,
                        "arrangements": [
                            {
                                "arrangement_id": a["arrangement_id"],
                                "name": a.get("name"),
                                "bpm": a.get("bpm"),
                                "sequence_len": len(a.get("sequence") or []),
                                "has_chord_chart": a.get("has_chord_chart", False),
                            }
                            for a in arrangements
                        ],
                    }
                )
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", "matches": matches, "count": len(matches)}

    @mcp.tool()
    async def pco_get_chart(
        song_id: str, arrangement_id: str | None = None
    ) -> dict[str, Any]:
        """Fetch the normalized chart for a song's arrangement.

        Returns `{status, chart: {song_id, arrangement_id, title,
        ccli_number, key, bpm, meter, sequence: [labels...],
        sections: [{label, role, lyrics}], warnings}}`. Defaults to the
        first arrangement; a warning lists the alternatives when several
        exist. Falls back to parsing the arrangement's ChordPro chord_chart
        when the sections endpoint carries no lyrics.
        """
        client = PCOClient()
        try:
            chart = await client.get_chart(str(song_id), arrangement_id)
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", "chart": chart.to_dict()}

    @mcp.tool()
    async def pco_my_schedule() -> dict[str, Any]:
        """List the upcoming services you're scheduled on in Planning Center.

        Returns `{status, services: [{date, dates, service_type_id,
        service_type_name, plan_id, team, position, status, organization,
        setlist_available}]}`, soonest first. `setlist_available` is false
        for services in another organization (the token only covers its own
        org). Pass a date or plan_id/service_type_id on to pco_get_setlist.
        """
        client = PCOClient()
        try:
            services = await client.my_schedule()
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", "services": services, "count": len(services)}

    @mcp.tool()
    async def pco_get_setlist(
        date: str | None = None,
        plan_id: str | None = None,
        service_type_id: str | None = None,
    ) -> dict[str, Any]:
        """Get a service's song list with the key each song is played in.

        Use this to prepare practice tracks ("next Sunday's set", "the
        Christmas Eve songs"). Pick the service by:
          - nothing: your next scheduled service whose setlist is readable;
          - date: "YYYY-MM-DD", matched against your schedule (pco_my_schedule);
          - plan_id + service_type_id: any plan, scheduled on or not.

        Returns `{status, setlist: {title, date, dates, plan_id,
        service_type_id, songs: [{position, title, item_title, key,
        ending_key, chart_key, arrangement, bpm, meter, sequence, author,
        ccli_number, length_sec (arrangement), plan_length_sec
        (this service's planned length), song_id, arrangement_id, key_id,
        item_id}]}}`. `key` is the key chosen
        for this service — use it as the practice-pack target key.
        `chart_key` is the arrangement's chart key, which may differ.
        """
        client = PCOClient()
        try:
            target = await _resolve_plan(client, date, plan_id, service_type_id)
            if "status" in target:
                return target
            setlist = await client.get_setlist(target["service_type_id"], target["plan_id"])
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", "setlist": setlist}

    @mcp.tool()
    async def pco_audit_practice_tracks(
        date: str | None = None,
        plan_id: str | None = None,
        service_type_id: str | None = None,
    ) -> dict[str, Any]:
        """Check each song in a service for a usable full-mix practice track.

        Flags songs with no full mix in the service key: only instrument Up
        Mixes ("Bass Mix", "EG Mix"...), only a YouTube link or original-key
        recording, only a medley file, a wrong key tag, or no audio at all —
        and suggests how to recover one. Pick the service like
        pco_get_setlist (nothing = next readable service; date "YYYY-MM-DD";
        or plan_id + service_type_id).

        Metadata only: reads filenames, file sizes and where each file is
        attached (Key = service-key material, Arrangement = original key).
        Nothing is downloaded or streamed, so Planning Center license counts
        are untouched. It can rule files out but not confirm them, so the best
        grade is UNVERIFIED ("full-mix candidate found"); GOOD needs the audio
        checks in docs/RESEARCH_PRACTICE_TRACK_QUALITY.md (not built yet).

        Returns `{status, audit: {title, date, plan_id, service_type_id,
        stage, summary: {songs, with_full_mix_candidate, without_full_mix,
        by_status}, songs: [{position, title, service_key, chart_key, grade
        (UNVERIFIED|USABLE|BAD), status (full_mix_candidate|medley_only|
        up_mixes_only|reference_only|wrong_key_only|no_audio), reasons,
        recommended: {filename, ...} | null, recovery (average_up_mixes|
        rebalance_single_up_mix|transpose_original_upload|
        transpose_original_from_link|transpose_wrong_key_candidate|
        request_material) | null, files: [{filename, role, scope, key_tag,
        key_check, mix, file_size_mb, reasons, duplicate_of?}]}]}}`.
        """
        client = PCOClient()
        try:
            target = await _resolve_plan(client, date, plan_id, service_type_id)
            if "status" in target:
                return target
            setlist = await client.get_setlist(target["service_type_id"], target["plan_id"])
            attachments = await client.list_plan_attachments(
                target["service_type_id"], target["plan_id"]
            )
        except PCONotConfigured as exc:
            return {"status": "not_configured", "error": str(exc)}
        except PCOError as exc:
            return _err(exc)
        return {"status": "ok", "audit": audit_setlist(setlist, attachments)}
