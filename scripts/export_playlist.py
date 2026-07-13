"""Export YouTube Music playlists or library data to CSV.

Usage:
    python export_playlist.py "<playlist name or ID>" [-o out.csv]
    python export_playlist.py --liked            [-o liked_songs.csv]
    python export_playlist.py --history          [-o history.csv]
    python export_playlist.py --library-songs    [-o library_songs.csv]
    python export_playlist.py --library-artists  [-o library_artists.csv]

Track exports share the toolkit's standard columns
(Title, Artist, Album, Duration, Video ID) so they can be fed back into
update_playlist.py --from-export, used as search_songs.py input, or given
to fetch_lyrics.py. History rows add a Played column; artist exports use
Artist/Browse ID columns.
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ytm_common import safe_filename, write_tracks_csv


def resolve_playlist(yt, name_or_id):
    """Match a library playlist by exact name (case-insensitive), else treat
    the argument as a playlist ID."""
    playlists = yt.get_library_playlists(limit=None)
    matches = [p for p in playlists
               if (p.get("title") or "").strip().casefold()
               == name_or_id.strip().casefold()]
    if len(matches) > 1:
        print(f"Multiple playlists named '{name_or_id}':")
        for p in matches:
            print(f"  {p['playlistId']}  ({p.get('count', '?')} songs)")
        sys.exit("Rerun with the Playlist ID instead of the name.")
    if matches:
        return matches[0]["playlistId"], matches[0].get("title") or name_or_id
    return name_or_id, name_or_id  # assume it's an ID


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("playlist", nargs="?", default=None,
                    help="playlist name or ID to export")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--liked", action="store_true")
    mode.add_argument("--history", action="store_true")
    mode.add_argument("--library-songs", action="store_true")
    mode.add_argument("--library-artists", action="store_true")
    ap.add_argument("--limit", type=int, default=5000,
                    help="max items for liked/library exports (default 5000)")
    ap.add_argument("-o", "--output", type=Path, default=None)
    args = ap.parse_args()

    flags = [args.liked, args.history, args.library_songs, args.library_artists]
    if args.playlist is None and not any(flags):
        ap.error("give a playlist name/ID or one of --liked/--history/"
                 "--library-songs/--library-artists")
    if args.playlist is not None and any(flags):
        ap.error("give either a playlist or a --flag, not both")

    from ytm_common import get_client
    yt = get_client()

    if args.history:
        tracks = yt.get_history()
        out = args.output or Path("history.csv")
        write_tracks_csv(out, tracks, extra_fields=["Played"],
                         extra_getter=lambda t: {"Played": t.get("played", "")})
        print(f"Exported {len(tracks)} history entries to {out}")
        print("(History is whatever the YT Music history page shows - "
              "roughly the last couple hundred plays.)")
        return

    if args.liked:
        tracks = (yt.get_liked_songs(limit=args.limit) or {}).get("tracks") or []
        out = args.output or Path("liked_songs.csv")
        write_tracks_csv(out, tracks)
        print(f"Exported {len(tracks)} liked songs to {out}")
        return

    if args.library_songs:
        tracks = yt.get_library_songs(limit=args.limit) or []
        out = args.output or Path("library_songs.csv")
        write_tracks_csv(out, tracks)
        print(f"Exported {len(tracks)} library songs to {out}")
        return

    if args.library_artists:
        artists = yt.get_library_artists(limit=args.limit) or []
        out = args.output or Path("library_artists.csv")
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Artist", "Browse ID"])
            for a in artists:
                w.writerow([a.get("artist", ""), a.get("browseId", "")])
        print(f"Exported {len(artists)} artists to {out}")
        return

    pid, title = resolve_playlist(yt, args.playlist)
    playlist = yt.get_playlist(pid, limit=None)
    tracks = playlist.get("tracks") or []
    out = args.output or Path(f"playlist_export_{safe_filename(title)}.csv")
    write_tracks_csv(out, tracks)
    print(f"Exported '{playlist.get('title', title)}' "
          f"({len(tracks)} songs) to {out}")


if __name__ == "__main__":
    main()
