"""Create or update a YouTube Music playlist from a reviewed matches CSV.

Usage:
    python update_playlist.py <matches.csv> "<playlist name>" [options]

Behavior:
  * Playlist doesn't exist  -> it is created with the picked songs.
  * Playlist exists         -> current contents are backed up to a CSV, a diff
    (adds / removes / version swaps) is computed and written to
    diff_<name>.csv, and then:
      - safe updates (removes nothing, adds <= --max-adds, default 10)
        are applied
      - anything destructive (removes, swaps) or large (> --max-adds adds)
        requires --force; without it, NOTHING is changed and the script
        exits with code 2 so callers notice.

A "swap" is a removed song and an added song that look like the same track
(similar title/artist) - i.e. the matches CSV picked a different version
than what's in the playlist. Swaps are always gated behind --force.

Backups go to <--backup-dir>/<playlist name>/<timestamp>.csv; the newest
--keep-backups (default 3) are retained. Restore by feeding a backup CSV to
search-free re-creation: each backup has Video IDs, so
    python update_playlist.py --from-export <backup.csv> "<name>" --force
(--from-export treats a plain track CSV as the desired state).

Options:
    --force            allow removes/swaps/large adds
    --max-adds N       adds above N need --force when updating (default 10)
    --backup-dir DIR   where backups go (default: backups)
    --keep-backups N   backups kept per playlist (default 3)
    --playlist-id ID   skip name lookup (needed if two playlists share a name)
    --privacy P        PRIVATE/PUBLIC/UNLISTED for newly created playlists
    --from-export      input is a track CSV (Title,Artist,...,Video ID)
                       instead of a matches CSV
"""

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ytm_common import (load_picks, safe_filename, similarity,
                        write_tracks_csv)

SWAP_THRESHOLD = 0.70


def load_export(path):
    """Read a plain track CSV (export/backup) as the desired state."""
    picked, skipped = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            vid = (row.get("Video ID") or "").strip()
            title = (row.get("Title") or "").strip()
            artist = (row.get("Artist") or "").strip()
            if not title and not vid:
                continue
            if vid:
                picked.append((title, artist, vid))
            else:
                skipped.append(f"{title} - {artist}")
    return picked, skipped


def find_playlist(yt, name):
    """Return (playlistId or None). Exits if the name is ambiguous."""
    matches = [p for p in yt.get_library_playlists(limit=None)
               if (p.get("title") or "").strip().casefold() == name.strip().casefold()]
    if len(matches) > 1:
        print(f"Multiple playlists named '{name}':")
        for p in matches:
            print(f"  {p['playlistId']}  ({p.get('count', '?')} songs)")
        sys.exit("Rerun with --playlist-id to say which one you mean.")
    return matches[0]["playlistId"] if matches else None


def diff_tracks(current, desired):
    """current: ytmusicapi track dicts; desired: [(title, artist, vid)].

    Returns (adds, removes, swaps):
      adds    [(title, artist, vid)]
      removes [track dict]
      swaps   [(removed track dict, added (title, artist, vid))]  (subset of both)
    """
    current_ids = {t.get("videoId") for t in current if t.get("videoId")}
    desired_ids = {vid for _, _, vid in desired}

    adds = [d for d in desired if d[2] not in current_ids]
    removes = [t for t in current if t.get("videoId") not in desired_ids]

    swaps, used = [], set()
    for t in removes:
        t_title = t.get("title", "")
        t_artist = ", ".join(a.get("name", "") for a in t.get("artists") or []
                             if a.get("name"))
        best, best_sim = None, 0.0
        for i, (title, artist, vid) in enumerate(adds):
            if i in used:
                continue
            sim = 0.6 * similarity(t_title, title) + 0.4 * similarity(t_artist, artist)
            if sim > best_sim:
                best, best_sim = i, sim
        if best is not None and best_sim >= SWAP_THRESHOLD:
            used.add(best)
            swaps.append((t, adds[best]))
    return adds, removes, swaps


def backup_playlist(playlist, name, backup_dir, keep):
    folder = Path(backup_dir) / safe_filename(name)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = write_tracks_csv(folder / f"{stamp}.csv", playlist.get("tracks") or [])
    old = sorted(folder.glob("*.csv"))
    for p in old[:-keep] if keep > 0 else []:
        p.unlink()
    print(f"Backed up current playlist to {path}")
    return path


def write_diff(name, adds, removes, swaps):
    path = Path(f"diff_{safe_filename(name)}.csv")
    swap_removed = {id(t) for t, _ in swaps}
    swap_added = {a[2] for _, a in swaps}
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Action", "Title", "Artist", "Video ID", "Swap Pair"])
        for i, (t, a) in enumerate(swaps, 1):
            artist = ", ".join(x.get("name", "") for x in t.get("artists") or [])
            w.writerow(["swap-out", t.get("title", ""), artist,
                        t.get("videoId", ""), f"swap{i}"])
            w.writerow(["swap-in", a[0], a[1], a[2], f"swap{i}"])
        for title, artist, vid in adds:
            if vid not in swap_added:
                w.writerow(["add", title, artist, vid, ""])
        for t in removes:
            if id(t) not in swap_removed:
                artist = ", ".join(x.get("name", "") for x in t.get("artists") or [])
                w.writerow(["remove", t.get("title", ""), artist,
                            t.get("videoId", ""), ""])
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input_csv", type=Path)
    ap.add_argument("playlist_name")
    ap.add_argument("--force", action="store_true",
                    help="allow removes, swaps, and adds beyond --max-adds")
    ap.add_argument("--max-adds", type=int, default=10)
    ap.add_argument("--backup-dir", default="backups")
    ap.add_argument("--keep-backups", type=int, default=3)
    ap.add_argument("--playlist-id", default=None)
    ap.add_argument("--privacy", default="PRIVATE",
                    choices=["PRIVATE", "PUBLIC", "UNLISTED"])
    ap.add_argument("--from-export", action="store_true",
                    help="input is a plain track CSV, not a matches CSV")
    ap.add_argument("--description", default=None)
    args = ap.parse_args()

    loader = load_export if args.from_export else load_picks
    picked, skipped = loader(args.input_csv)
    if not picked:
        sys.exit("No usable rows with a Video ID found; nothing to do.")

    # dedupe, preserving order
    seen, desired = set(), []
    for title, artist, vid in picked:
        if vid not in seen:
            seen.add(vid)
            desired.append((title, artist, vid))

    from ytm_common import get_client
    yt = get_client()

    pid = args.playlist_id or find_playlist(yt, args.playlist_name)

    if pid is None:
        # ---- create mode: nothing to destroy, no gate
        print(f"Playlist '{args.playlist_name}' not found - creating it "
              f"with {len(desired)} songs...")
        pid = yt.create_playlist(
            args.playlist_name,
            args.description or f"Built from {args.input_csv.name}",
            privacy_status=args.privacy,
            video_ids=[vid for _, _, vid in desired],
        )
        print(f"Created: https://music.youtube.com/playlist?list={pid}")
    else:
        # ---- update mode
        playlist = yt.get_playlist(pid, limit=None)
        current = playlist.get("tracks") or []
        adds, removes, swaps = diff_tracks(current, desired)

        if not adds and not removes:
            print(f"'{args.playlist_name}' is already up to date "
                  f"({len(current)} songs). Nothing to do.")
            return

        diff_path = write_diff(args.playlist_name, adds, removes, swaps)
        print(f"Diff vs current playlist ({len(current)} songs): "
              f"+{len(adds)} / -{len(removes)} ({len(swaps)} look like version swaps)")
        print(f"Diff written to {diff_path}")

        needs_force = bool(removes) or len(adds) > args.max_adds
        if needs_force and not args.force:
            print("\nThis update removes songs and/or adds more than "
                  f"{args.max_adds}; NOTHING was changed.")
            print("Review the diff, then rerun with --force to apply it.")
            sys.exit(2)

        backup_playlist(playlist, args.playlist_name,
                        args.backup_dir, args.keep_backups)

        if adds:
            yt.add_playlist_items(pid, videoIds=[vid for _, _, vid in adds])
            print(f"Added {len(adds)} songs.")
        if removes:
            missing_set = [t for t in removes if not t.get("setVideoId")]
            removable = [t for t in removes if t.get("setVideoId")]
            if removable:
                yt.remove_playlist_items(pid, removable)
                print(f"Removed {len(removable)} songs.")
            if missing_set:
                print(f"WARNING: {len(missing_set)} songs could not be removed "
                      "(no setVideoId - is this playlist owned by you?)")
        print(f"Done: https://music.youtube.com/playlist?list={pid}")

    if skipped:
        print(f"\nSkipped (no pick / no Video ID) - {len(skipped)}:")
        for s in skipped:
            print(f"  - {s}")


if __name__ == "__main__":
    main()
