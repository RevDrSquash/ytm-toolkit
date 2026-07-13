"""Fetch lyrics for every song in a CSV and compute words-per-minute.

Usage:
    python fetch_lyrics.py <csv_file> [--out-dir lyrics] [--summary lyrics_summary.csv]

Accepts either:
  * a matches CSV from search_songs.py (only picked rows are used), or
  * any track CSV with Title/Artist/Video ID columns
    (playlist exports, backups, etc.)

Writes one text file per song to --out-dir (default: lyrics/) and a summary
CSV with word counts and words-per-minute where a Duration column was
available. Songs without lyrics on YT Music are listed in the summary with
Has Lyrics = no.
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ytm_common import load_picks, safe_filename


def parse_duration(text):
    """'3:45' or '1:02:03' -> seconds, else None."""
    if not text:
        return None
    parts = str(text).strip().split(":")
    try:
        parts = [int(p) for p in parts]
    except ValueError:
        return None
    sec = 0
    for p in parts:
        sec = sec * 60 + p
    return sec or None


def load_songs(path):
    """Return [(title, artist, video_id, duration_seconds_or_None)]."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        rows = list(reader)

    if {"Group", "Pick"} <= fields:  # matches CSV: picked rows only
        picked, _ = load_picks(path)
        durations = {}
        for r in rows:
            if r.get("Pick", "").strip() and r.get("Video ID"):
                durations[r["Video ID"].strip()] = parse_duration(r.get("Duration"))
        return [(t, a, v, durations.get(v)) for t, a, v in picked]

    if "Video ID" not in fields:
        sys.exit(f"{Path(path).name} has no 'Video ID' column. Use a matches "
                 "CSV or a playlist export.")
    songs = []
    for r in rows:
        vid = (r.get("Video ID") or "").strip()
        if vid:
            songs.append(((r.get("Title") or "").strip(),
                          (r.get("Artist") or "").strip(),
                          vid, parse_duration(r.get("Duration"))))
    return songs


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_file", type=Path)
    ap.add_argument("--out-dir", type=Path, default=Path("lyrics"))
    ap.add_argument("--summary", type=Path, default=None,
                    help="summary CSV (default: lyrics_summary_<input>.csv)")
    args = ap.parse_args()

    songs = load_songs(args.csv_file)
    if not songs:
        sys.exit("No songs with a Video ID found in the input.")
    summary_path = args.summary or args.csv_file.with_name(
        f"lyrics_summary_{args.csv_file.stem}.csv")

    from ytm_common import get_client
    yt = get_client()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Fetching lyrics for {len(songs)} songs into {args.out_dir}/ ...\n")

    summary, found = [], 0
    for title, artist, vid, duration in songs:
        text = None
        try:
            watch = yt.get_watch_playlist(videoId=vid)
            browse_id = watch.get("lyrics")
            if browse_id:
                text = (yt.get_lyrics(browse_id) or {}).get("lyrics")
        except Exception as e:  # noqa: BLE001 - one bad song shouldn't stop the run
            print(f"  ERROR {title} - {artist}: {e}")

        if text:
            found += 1
            fname = args.out_dir / f"{safe_filename(f'{artist} - {title}')}.txt"
            fname.write_text(text, encoding="utf-8")
            words = len(text.split())
            wpm = round(words / (duration / 60), 1) if duration else ""
            summary.append([title, artist, vid, "yes", words,
                            duration or "", wpm])
            print(f"  OK    {title} - {artist}  ({words} words"
                  f"{f', {wpm} wpm' if wpm else ''})")
        else:
            summary.append([title, artist, vid, "no", "", duration or "", ""])
            print(f"  NONE  {title} - {artist}")

    with open(summary_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Title", "Artist", "Video ID", "Has Lyrics", "Words",
                    "Duration (s)", "Words Per Minute"])
        w.writerows(summary)

    print(f"\nLyrics found for {found}/{len(songs)} songs.")
    print(f"Summary saved to {summary_path}")


if __name__ == "__main__":
    main()
