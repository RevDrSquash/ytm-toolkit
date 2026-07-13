"""List your YouTube Music library playlists (name, song count, ID).

Usage:
    python list_playlists.py [-o playlists.csv]
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="also write the list to a CSV")
    args = ap.parse_args()

    from ytm_common import get_client
    yt = get_client()
    playlists = yt.get_library_playlists(limit=None)

    width = max((len(p.get("title", "")) for p in playlists), default=10)
    print(f"{'Name':<{width}}  {'Songs':>5}  Playlist ID")
    for p in playlists:
        print(f"{p.get('title', ''):<{width}}  {str(p.get('count', '?')):>5}  "
              f"{p.get('playlistId', '')}")
    print(f"\n{len(playlists)} playlists.")

    if args.output:
        with open(args.output, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Name", "Songs", "Playlist ID"])
            for p in playlists:
                w.writerow([p.get("title", ""), p.get("count", ""),
                            p.get("playlistId", "")])
        print(f"Saved to {args.output}")


if __name__ == "__main__":
    main()
