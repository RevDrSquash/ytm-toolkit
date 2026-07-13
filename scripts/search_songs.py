"""Stage 1: search YouTube Music for each song in a CSV and save match candidates.

Usage:
    python search_songs.py <csv_file> [-o matches.csv] [--candidates N]
                           [--profile official|karaoke]

Examples:
    python search_songs.py playlist_warmup.csv
    python search_songs.py playlist_warmup.csv --profile karaoke -o matches_karaoke.csv

Reads Title/Artist columns (other columns are ignored) and writes a matches CSV
(default: matches_<input name>.csv) with up to N candidates per song, best first.

Profiles control what "the right version" means:
  official  - the canonical recording; karaoke/cover/tribute/live versions
              are penalized (default)
  karaoke   - karaoke/instrumental versions with known karaoke channels
              boosted; original recordings rank low

The best candidate is auto-picked (Pick = X) when the match looks confident.
Low-confidence songs get 'REVIEW' in the Note column and NO pick - open the
file in Excel, look at the candidates, and put an X in the Pick column of the
version you want (or paste a videoId of your own on any row).

Then run:  python make_playlist.py <matches.csv> "<Playlist Name>"
      or:  python update_playlist.py <matches.csv> "<Playlist Name>"
"""

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ytm_common import clean_title, norm, similarity, strip_all_parens

AUTO_PICK_THRESHOLD = 70

FIELDS = [
    "Group", "CSV Title", "CSV Artist", "Pick", "Rank", "Match Title",
    "Match Artist", "Album", "Duration", "Type", "Video ID", "Score", "Note",
]

# keyword weights: negative weights only apply when the word was NOT part of
# what the user asked for; positive weights always apply when present.
PROFILES = {
    "official": {
        "query_suffix": "",
        "type_bonus": {"song": 25, "video": 5},
        "artist_mode": "match",     # candidate artist should BE the wanted artist
        "artist_weight": 35,
        "keywords": [
            ("karaoke", -50), ("instrumental", -40), ("tribute", -35),
            ("cover", -30), ("8-bit", -30), ("lullaby", -30),
            ("made famous by", -30), ("in the style of", -40),
            ("remix", -15), ("re-recorded", -10), ("demo", -10),
            ("live", -15),
        ],
        "channel_bonus": {},
    },
    "karaoke": {
        "query_suffix": " karaoke",
        "type_bonus": {"song": 10, "video": 10},   # karaoke lives in videos too
        "artist_mode": "mention",   # wanted artist should APPEAR somewhere
        "artist_weight": 25,
        "keywords": [
            ("karaoke", 35), ("instrumental", 10), ("in the style of", 10),
            ("originally performed", 10), ("made famous", 10),
            ("backing track", 10), ("live", -20), ("remix", -10),
            ("cover", -15), ("8-bit", -20), ("lullaby", -25),
        ],
        "channel_bonus": {
            "sing king": 20, "karafun": 20, "stingray karaoke": 15,
            "zoom karaoke": 15, "party tyme": 15, "prosound": 10,
            "karaoke version": 10,
        },
        # a result with none of these markers is probably not a karaoke
        # track at all -> keep it below the auto-pick threshold
        "missing_all_penalty": (["karaoke", "instrumental", "backing track"], -20),
    },
}


def score_candidate(cand: dict, want_title: str, want_artist: str,
                    profile: dict) -> int:
    """Score a search result against the requested title/artist. Higher = better."""
    got_title = cand.get("title") or ""
    got_artists = [a.get("name", "") for a in cand.get("artists", []) if a.get("name")]
    got_artist = ", ".join(got_artists)
    album = (cand.get("album") or {}).get("name", "") if cand.get("album") else ""

    score = 0.0

    rtype = str(cand.get("resultType") or cand.get("category") or "").lower()
    score += profile["type_bonus"].get(rtype, 0)

    # Title similarity across raw / trailing-paren-stripped / all-brackets-stripped.
    tsim = max(
        similarity(got_title, want_title),
        similarity(clean_title(got_title), clean_title(want_title)),
        similarity(strip_all_parens(got_title), strip_all_parens(want_title)),
    )
    score += 40 * tsim

    haystack = norm(f"{got_title} {got_artist} {album}")
    wanted = norm(f"{want_title} {want_artist}")

    # Artist score depends on profile intent.
    import re as _re
    wa_first = norm(_re.split(r"\s+(?:featuring|feat\.?|&|and)\s+", want_artist, 1,
                              flags=_re.IGNORECASE)[0])
    if profile["artist_mode"] == "match":
        best = 0.0
        for ga in map(norm, got_artists) or [""]:
            if ga and (ga == norm(want_artist) or ga == wa_first):
                best = max(best, 1.0)
            elif ga and (ga in norm(want_artist) or wa_first in ga or ga in wa_first):
                best = max(best, 0.8)
            else:
                best = max(best, similarity(ga, wa_first))
        score += profile["artist_weight"] * best
    else:  # "mention": the original artist's name shows up in title/artist/album
        score += profile["artist_weight"] * (1.0 if wa_first and wa_first in haystack
                                             else 0.0)

    for word, weight in profile["keywords"]:
        w = norm(word)
        if weight > 0:
            if w in haystack:
                score += weight
        elif w in haystack and w not in wanted:
            score += weight

    for channel, bonus in profile["channel_bonus"].items():
        if norm(channel) in haystack:
            score += bonus

    markers, penalty = profile.get("missing_all_penalty", ([], 0))
    if markers and not any(norm(m) in haystack for m in markers):
        score += penalty

    return round(score)


def gather_candidates(yt, title: str, artist: str, limit: int,
                      profile: dict) -> list:
    """Search several ways, dedupe by videoId, return scored candidates, best first."""
    suffix = profile["query_suffix"]
    queries = [f"{title} {artist}{suffix}"]
    if clean_title(title) != title:
        queries.append(f"{clean_title(title)} {artist}{suffix}")

    seen, cands = set(), []
    for query in queries:
        for flt in ("songs", None):
            try:
                results = yt.search(query, filter=flt, limit=limit)
            except Exception as e:  # noqa: BLE001 - keep going on flaky queries
                print(f"    search error ({query!r}, filter={flt}): {e}")
                continue
            for r in results:
                vid = r.get("videoId")
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                r["_score"] = score_candidate(r, title, artist, profile)
                cands.append(r)

    cands.sort(key=lambda r: r["_score"], reverse=True)
    return cands[:limit]


def candidate_row(group: int, title: str, artist: str, rank: int, cand: dict) -> dict:
    return {
        "Group": group,
        "CSV Title": title,
        "CSV Artist": artist,
        "Pick": "",
        "Rank": rank,
        "Match Title": cand.get("title", "?"),
        "Match Artist": ", ".join(
            a.get("name", "") for a in cand.get("artists", []) if a.get("name")
        ),
        "Album": (cand.get("album") or {}).get("name", "") if cand.get("album") else "",
        "Duration": cand.get("duration", ""),
        "Type": cand.get("resultType", ""),
        "Video ID": cand["videoId"],
        "Score": cand["_score"],
        "Note": "",
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_file", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="matches CSV to write (default: matches_<input>.csv)")
    ap.add_argument("--candidates", type=int, default=5,
                    help="max candidates to keep per song (default: 5)")
    ap.add_argument("--profile", choices=sorted(PROFILES), default="official",
                    help="what counts as the right version (default: official)")
    args = ap.parse_args()

    profile = PROFILES[args.profile]
    out_path = args.output or args.csv_file.with_name(f"matches_{args.csv_file.stem}.csv")

    from ytm_common import get_client  # import here so --help works without auth
    yt = get_client()

    with open(args.csv_file, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("Title")]

    print(f"Searching for {len(rows)} songs "
          f"({args.candidates} candidates each, profile={args.profile})...\n")
    out_rows, n_auto, n_review, n_miss = [], 0, 0, 0

    for group, row in enumerate(rows, 1):
        title, artist = row["Title"].strip(), row["Artist"].strip()
        cands = gather_candidates(yt, title, artist, args.candidates, profile)

        if not cands:
            n_miss += 1
            print(f"  MISS    {title} - {artist}")
            out_rows.append({**{k: "" for k in FIELDS}, "Group": group,
                             "CSV Title": title, "CSV Artist": artist,
                             "Type": "MISS", "Note": "no results - add a Video ID manually"})
            continue

        rows_for_song = [candidate_row(group, title, artist, i, c)
                         for i, c in enumerate(cands, 1)]
        best = rows_for_song[0]
        if cands[0]["_score"] >= AUTO_PICK_THRESHOLD:
            best["Pick"] = "X"
            best["Note"] = "auto-picked"
            n_auto += 1
            print(f"  OK      {title} - {artist}  ->  "
                  f"{best['Match Title']} - {best['Match Artist']} ({best['Score']})")
        else:
            best["Note"] = "REVIEW: low confidence - pick a row manually"
            n_review += 1
            print(f"  REVIEW  {title} - {artist}  (best: {best['Match Title']} - "
                  f"{best['Match Artist']}, score {best['Score']})")
        out_rows.extend(rows_for_song)

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(out_rows)

    print(f"\n{n_auto} auto-picked, {n_review} need review, {n_miss} not found.")
    print(f"Matches saved to {out_path.name}")
    if n_review or n_miss:
        print("Open it, put an X in the Pick column for the rows you want, then run:")
    else:
        print("Review it if you like, then run:")
    print(f'  python update_playlist.py {out_path.name} "<Playlist Name>"')


if __name__ == "__main__":
    main()
