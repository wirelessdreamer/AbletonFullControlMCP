"""Metadata-only audit of a plan's practice tracks: is there a full mix in key?

Implements the metadata stage (M1-M7) of docs/RESEARCH_PRACTICE_TRACK_QUALITY.md.
Pure functions over Planning Center data — no network, no audio. Metadata can
reject a file (no audio, link only, wrong key tag) but never confirm one: a
file named "Song - C" may still be a sloppily named Up Mix, a live capture or
the wrong edit. So the best a song can get here is ``UNVERIFIED`` (a full-mix
candidate exists); ``GOOD`` is reserved for the future audio stage.

The filename grammar is inferred from real church uploads, not a published
standard: a key tag (" - C", "-Bbm", "(D)"), "<Instrument> Mix" for Up Mixes,
"->" or "Transition" for medleys, "NNN Version" as an m:ss edit length,
"Shortened" for church edits, and an MMDDYY date (often a service recording).
"""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".ogg"}
LINK_TYPES = {"AttachmentYoutube", "AttachmentSpotify", "AttachmentVimeo", "AttachmentLink"}
SERVICE_SCOPES = {"Key", "Item"}  # files hung on the service key / plan item

_PITCH = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_KEY_RE = re.compile(
    r"(?:\s-\s*|-|\bin\s+|\()([A-G](?:#|b)?)(m(?:in(?:or)?)?)?(?=\s*(?:$|[\s)\-_.,]))"
)
_MIX_RE = re.compile(r"\b([A-Za-z]+(?:\s+(?:Guitar|Vox|Vocals?))?)\s+Mix\b", re.I)
_CLICK_GUIDE_RE = re.compile(r"\b(click|guide|cues?)\b", re.I)
_VERSION_RE = re.compile(r"\b(\d{1,2})([0-5]\d)\s+Version\b", re.I)
_DATE_RE = re.compile(r"(?<!\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(\d{2})(?!\d)")
_SHORT_RE = re.compile(r"\b(shortened|short|edit)\b", re.I)
_MEDLEY_RE = re.compile(r"->|→|\btransition\b", re.I)
_FULL_WORDS = {"full", "master", "original"}


def parse_key(text: str | None) -> tuple[int, bool] | None:
    """'Bbm' -> (10, True); 'C#' -> (1, False); None if not a key name."""
    m = re.fullmatch(r"\s*([A-G])(#|b)?(m(?:in(?:or)?)?)?\s*", text or "")
    if not m:
        return None
    pc = _PITCH[m.group(1)] + {"#": 1, "b": -1}.get(m.group(2) or "", 0)
    return pc % 12, bool(m.group(3))


def parse_filename(filename: str) -> dict[str, Any]:
    """Extract the tokens the audit grades on from one attachment filename."""
    stem = PurePath(filename).stem if PurePath(filename).suffix.lower() in AUDIO_EXTS else filename
    keys = _KEY_RE.findall(stem)
    key = (keys[-1][0] + ("m" if keys[-1][1] else "")) if keys else None
    mix = None
    for m in _MIX_RE.finditer(stem):
        word = m.group(1).strip()
        if word.lower() not in _FULL_WORDS:
            mix = word
    version = _VERSION_RE.search(stem)
    date = _DATE_RE.search(stem)
    return {
        "key": key,
        "mix": mix,
        "click_or_guide": bool(_CLICK_GUIDE_RE.search(stem)),
        "medley": bool(_MEDLEY_RE.search(stem)),
        "shortened": bool(_SHORT_RE.search(stem)),
        "version_sec": int(version.group(1)) * 60 + int(version.group(2)) if version else None,
        "date": f"20{date.group(3)}-{date.group(1)}-{date.group(2)}" if date else None,
    }


def _is_audio(att: dict[str, Any]) -> bool:
    if str(att.get("content_type") or "").startswith("audio/"):
        return True
    return PurePath(att.get("filename") or "").suffix.lower() in AUDIO_EXTS


def _norm_title(filename: str) -> str:
    """Name with key tags, extension and punctuation removed, for duplicate grouping."""
    stem = PurePath(filename).stem
    stem = _KEY_RE.sub(" ", stem)
    return re.sub(r"[^a-z0-9]", "", stem.lower())


def _key_agreement(file_key: str | None, service_key: str | None) -> str | None:
    want, got = parse_key(service_key), parse_key(file_key)
    if not want or not got:
        return None
    if want == got:
        return "match"
    if want[0] == got[0]:
        return "mode_differs"
    return "mismatch"


def classify_attachment(att: dict[str, Any], song: dict[str, Any]) -> dict[str, Any]:
    """M1-M4 + M6 + M7 for one attachment, relative to the song's service key."""
    tokens = parse_filename(att.get("filename") or "")
    scope = att.get("attachable_type")
    reasons: list[str] = []
    if att.get("pco_type") in LINK_TYPES:
        role = "reference_link"
    elif not _is_audio(att):
        role = "not_audio"
    elif tokens["medley"]:
        role = "medley"
    elif tokens["click_or_guide"] and (
        not tokens["mix"] or tokens["mix"].lower() in {"click", "guide", "cue", "cues"}
    ):
        role = "click_or_guide"
    elif tokens["mix"]:
        role = "up_mix"
    elif scope in SERVICE_SCOPES:
        role = "full_mix_candidate"
    else:
        # Arrangement/Song-level audio is the original recording; it only
        # counts as an in-key full mix when the chart key is the service key.
        role = "original_reference"
        if _key_agreement(song.get("chart_key"), song.get("key")) == "match":
            role = "full_mix_candidate"
            reasons.append("original_in_service_key")

    key_check = None
    if role in {"full_mix_candidate", "up_mix", "medley"}:
        key_check = _key_agreement(tokens["key"], song.get("key"))
        if tokens["key"] is None:
            reasons.append("no_key_tag")
        elif key_check == "mismatch":
            reasons.append("key_mismatch")
        elif key_check == "mode_differs":
            reasons.append("key_mode_differs")
    if tokens["date"] and role == "full_mix_candidate":
        reasons.append("dated_possibly_live")
    if tokens["shortened"]:
        reasons.append("shortened_edit")
    if tokens["version_sec"] and song.get("plan_length_sec"):
        diff = abs(tokens["version_sec"] - int(song["plan_length_sec"]))
        reasons.append("version_matches_plan_length" if diff <= 10 else "version_length_differs")
    if role != "not_audio" and _is_audio(att) and not att.get("downloadable"):
        reasons.append("stream_only")

    return {
        "attachment_id": att.get("attachment_id"),
        "filename": att.get("filename"),
        "role": role,
        "scope": scope,
        "file_size_mb": round((att.get("file_size") or 0) / 1e6, 1),
        "key_tag": tokens["key"],
        "key_check": key_check,
        "mix": tokens["mix"],
        "version_sec": tokens["version_sec"],
        "date": tokens["date"],
        "reasons": reasons,
    }


def _mark_duplicates(files: list[dict[str, Any]]) -> None:
    """M5: same normalized name -> keep the largest (likely higher bitrate)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for f in files:
        if f["role"] in {"full_mix_candidate", "up_mix", "medley"}:
            groups.setdefault(_norm_title(f["filename"]) + f"|{f['mix']}", []).append(f)
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda f: f["file_size_mb"], reverse=True)
        for dup in group[1:]:
            dup["duplicate_of"] = group[0]["attachment_id"]
            dup["reasons"].append("likely_lower_quality_duplicate")


def _recovery(files: list[dict[str, Any]]) -> str:
    """Recovery-ladder suggestion when no in-key full mix exists."""
    ups = {f["mix"].lower() for f in files if f["role"] == "up_mix" and f.get("key_check") != "mismatch"}
    if len(ups) >= 2:
        return "average_up_mixes"  # then Demucs-correct drums+vocals tilt
    if len(ups) == 1:
        return "rebalance_single_up_mix"
    if any(f["role"] == "original_reference" for f in files):
        return "transpose_original_upload"
    if any(f["role"] == "reference_link" for f in files):
        return "transpose_original_from_link"
    return "request_material"


def audit_song(song: dict[str, Any], attachments: list[dict[str, Any]]) -> dict[str, Any]:
    """Grade one setlist song from its attachments (metadata stage only)."""
    files = [classify_attachment(a, song) for a in attachments]
    files = [f for f in files if f["role"] != "not_audio"]
    _mark_duplicates(files)
    live = [f for f in files if "duplicate_of" not in f]
    candidates = [
        f for f in live
        if f["role"] == "full_mix_candidate" and f.get("key_check") not in {"mismatch"}
    ]
    wrong_key = [f for f in live if f["role"] == "full_mix_candidate" and f.get("key_check") == "mismatch"]
    medleys = [f for f in live if f["role"] == "medley"]
    ups = [f for f in live if f["role"] == "up_mix"]

    reasons: list[str] = []
    recommended = None
    recovery = None
    if candidates:
        # Prefer key-tagged, service-scoped, no length conflict with the
        # plan item, then largest file.
        candidates.sort(
            key=lambda f: (
                f["key_check"] == "match",
                f["scope"] in SERVICE_SCOPES,
                "version_length_differs" not in f["reasons"],
                f["file_size_mb"],
            ),
            reverse=True,
        )
        recommended = candidates[0]
        grade, status = "UNVERIFIED", "full_mix_candidate"
        reasons.append("full_mix_candidate")
        if len(candidates) > 1:
            reasons.append("multiple_candidates")
    elif medleys:
        grade, status = "USABLE", "medley_only"
        reasons.append("medley_only")
        recommended = max(medleys, key=lambda f: f["file_size_mb"])
    else:
        grade = "BAD"
        if wrong_key:
            status = "wrong_key_only"
            reasons.append("key_mismatch")
        elif ups:
            status = "up_mixes_only"
        elif any(f["role"] in {"reference_link", "original_reference"} for f in live):
            status = "reference_only"
        else:
            status = "no_audio"
        reasons.append("no_full_mix_in_key")
        recovery = "transpose_wrong_key_candidate" if wrong_key else _recovery(live)
    if ups:
        reasons.append("up_mixes:" + ",".join(sorted({f["mix"] for f in ups})))

    return {
        "position": song.get("position"),
        "title": song.get("title"),
        "service_key": song.get("key"),
        "chart_key": song.get("chart_key"),
        "grade": grade,
        "status": status,
        "reasons": reasons,
        "recommended": recommended,
        "recovery": recovery,
        "files": files,
    }


def attachments_for_song(
    song: dict[str, Any], attachments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Attachments hung on this song's item, song, arrangement or key."""
    owners = {
        ("Item", song.get("item_id")),
        ("Song", song.get("song_id")),
        ("Arrangement", song.get("arrangement_id")),
        ("Key", song.get("key_id")),
    }
    return [a for a in attachments if (a.get("attachable_type"), a.get("attachable_id")) in owners]


def audit_setlist(setlist: dict[str, Any], attachments: list[dict[str, Any]]) -> dict[str, Any]:
    songs = [audit_song(s, attachments_for_song(s, attachments)) for s in setlist.get("songs", [])]
    counts: dict[str, int] = {}
    for s in songs:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    return {
        "plan_id": setlist.get("plan_id"),
        "service_type_id": setlist.get("service_type_id"),
        "title": setlist.get("title"),
        "date": setlist.get("date"),
        "stage": "metadata_only",
        "summary": {
            "songs": len(songs),
            "with_full_mix_candidate": counts.get("full_mix_candidate", 0),
            "without_full_mix": sum(1 for s in songs if s["grade"] == "BAD"),
            "by_status": counts,
        },
        "songs": songs,
    }
