"""Shared helpers for the ytm-toolkit scripts: auth, client, CSV conventions.

Auth resolution order for browser.json (first hit wins):
  1. $YTM_TOOLKIT_AUTH        - full path to a browser.json file
  2. ~/.config/ytm-toolkit/browser.json
  3. ./browser.json           - current working directory

If no browser.json is found, a headers_raw.txt (raw "Copy request headers"
paste) is searched for in the same locations and browser.json is rebuilt
from it, saved beside the raw file.
"""

import csv
import json
import os
import re
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

# Headers ytmusicapi actually needs. Everything else from a browser paste is
# junk at best; 'content-encoding: gzip' actively breaks requests.
KEEP_HEADERS = {
    "accept", "accept-language", "content-type", "cookie", "origin",
    "referer", "user-agent", "x-goog-authuser", "x-goog-pageid", "x-origin",
}

TRACK_FIELDS = ["Title", "Artist", "Album", "Duration", "Video ID"]


# ---------------------------------------------------------------- auth

def _auth_candidates():
    env = os.environ.get("YTM_TOOLKIT_AUTH")
    if env:
        yield Path(env)
    yield Path.home() / ".config" / "ytm-toolkit" / "browser.json"
    yield Path.cwd() / "browser.json"


def load_auth() -> str:
    """Return path to a validated, sanitized browser.json (see module doc)."""
    auth_path = next((p for p in _auth_candidates() if p.exists()), None)

    headers = None
    if auth_path is not None:
        try:
            headers = json.loads(auth_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            print(f"WARNING: {auth_path} is not valid JSON (truncated paste?)")

    if headers is None:
        raw_path = next(
            (p.with_name("headers_raw.txt") for p in _auth_candidates()
             if p.with_name("headers_raw.txt").exists()),
            None,
        )
        if raw_path is None:
            locations = "\n  ".join(str(p) for p in _auth_candidates())
            sys.exit(
                "No usable auth found. Log into music.youtube.com, DevTools > "
                "Network > POST /browse > Copy request headers, and save the "
                "paste as headers_raw.txt (use a text editor, not a terminal "
                "paste) next to where browser.json should live:\n  " + locations
            )
        auth_path = raw_path.with_name("browser.json")
        print(f"Rebuilding {auth_path} from {raw_path.name}...")
        headers = {}
        for line in raw_path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition(":")
            # skip request line, pseudo-headers like :authority:, and junk
            if not sep or not name.strip() or name.startswith(":") or "/" in name:
                continue
            headers[name.strip().lower()] = value.strip()

    # sanitize: allowlist + auth-type marker (real hash is recomputed per request)
    headers = {k.lower(): v for k, v in headers.items() if k.lower() in KEEP_HEADERS}
    headers["authorization"] = "SAPISIDHASH recomputed_at_runtime"

    cookie = headers.get("cookie", "")
    if "__Secure-3PAPISID=" not in cookie:
        sys.exit(
            "Cookie is missing or incomplete (no __Secure-3PAPISID). "
            "Re-copy the request headers and save the full paste to headers_raw.txt."
        )

    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(json.dumps(headers, indent=2), encoding="utf-8")
    return str(auth_path)


def get_client():
    from ytmusicapi import YTMusic
    return YTMusic(load_auth())


# ---------------------------------------------------------------- text utils

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def clean_title(title: str) -> str:
    """Strip a trailing parenthetical like '(Live)'."""
    return re.sub(r"\s*\(.*?\)\s*$", "", title or "").strip()


def strip_all_parens(title: str) -> str:
    """Strip every (...) and [...] segment anywhere in the title."""
    return re.sub(r"\s*[\(\[].*?[\)\]]", "", title or "").strip()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def safe_filename(s: str) -> str:
    return re.sub(r"[^\w\- .]+", "_", s).strip() or "untitled"


# ---------------------------------------------------------------- CSV helpers

def track_row(t: dict) -> dict:
    return {
        "Title": t.get("title", ""),
        "Artist": ", ".join(a.get("name", "") for a in t.get("artists") or []
                            if a.get("name")),
        "Album": (t.get("album") or {}).get("name", "") if t.get("album") else "",
        "Duration": t.get("duration", ""),
        "Video ID": t.get("videoId", "") or "",
    }


def write_tracks_csv(path, tracks, extra_fields=(), extra_getter=None):
    """Write track dicts (ytmusicapi shape) to a CSV in the standard format."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = TRACK_FIELDS + list(extra_fields)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t in tracks:
            row = track_row(t)
            if extra_getter:
                row.update(extra_getter(t))
            w.writerow(row)
    return path


def load_picks(path):
    """Read a matches CSV (from search_songs.py).

    Return (picked, skipped): picked is [(title, artist, video_id)] in file
    order (one per Group, the row whose Pick column is non-empty); skipped is
    ["title - artist"] for groups with no usable pick.
    """
    from collections import OrderedDict
    groups = OrderedDict()
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"Group", "CSV Title", "CSV Artist", "Pick", "Video ID"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"{Path(path).name} doesn't look like a matches CSV "
                     f"(missing columns: {', '.join(sorted(missing))}). "
                     "Run search_songs.py first.")
        for row in reader:
            key = row["Group"] or f"{row['CSV Title']}|{row['CSV Artist']}"
            groups.setdefault(key, []).append(row)

    picked, skipped = [], []
    for rows in groups.values():
        title, artist = rows[0]["CSV Title"], rows[0]["CSV Artist"]
        chosen = [r for r in rows if r["Pick"].strip()]
        if len(chosen) > 1:
            print(f"  WARNING: multiple picks for {title} - {artist}; using rank "
                  f"{chosen[0].get('Rank', '?')}")
        if chosen and chosen[0]["Video ID"].strip():
            picked.append((title, artist, chosen[0]["Video ID"].strip()))
        else:
            skipped.append(f"{title} - {artist}")
    return picked, skipped
