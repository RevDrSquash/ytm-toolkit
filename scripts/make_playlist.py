"""Create a NEW YouTube Music playlist from a reviewed matches CSV.

Usage:
    python make_playlist.py <matches.csv> "<playlist name>" [--description TEXT]

This is the simple create-only stage: it never touches existing playlists.
If a playlist with this name already exists you'll get a second one with the
same name (YouTube Music allows that) - use update_playlist.py instead when
you want create-or-update semantics with diffs and backups.

Input is the CSV written by search_songs.py. For each song (Group), the row
whose Pick column is non-empty is used. Songs with no picked row are skipped
(listed at the end).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ytm_common import load_picks


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("matches_csv", type=Path)
    ap.add_argument("playlist_name")
    ap.add_argument("--description", default=None)
    ap.add_argument("--privacy", default="PRIVATE",
                    choices=["PRIVATE", "PUBLIC", "UNLISTED"])
    args = ap.parse_args()

    picked, skipped = load_picks(args.matches_csv)
    if not picked:
        sys.exit("No picked rows with a Video ID found; nothing to do. "
                 "Put an X in the Pick column for the versions you want.")

    seen, video_ids = set(), []
    for title, artist, vid in picked:
        if vid in seen:
            print(f"  note: duplicate video for {title} - {artist}; added once")
            continue
        seen.add(vid)
        video_ids.append(vid)

    print(f"Creating playlist with {len(video_ids)} songs...")

    from ytm_common import get_client
    yt = get_client()
    playlist_id = yt.create_playlist(
        args.playlist_name,
        args.description or f"Built from {args.matches_csv.name}",
        privacy_status=args.privacy,
        video_ids=video_ids,
    )
    print(f"\nCreated '{args.playlist_name}' with {len(video_ids)} songs.")
    print(f"https://music.youtube.com/playlist?list={playlist_id}")

    if skipped:
        print(f"\nSkipped (no pick / no Video ID) - {len(skipped)}:")
        for s in skipped:
            print(f"  - {s}")


if __name__ == "__main__":
    main()
