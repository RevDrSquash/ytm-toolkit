---
name: ytm-playlists
description: >
  This skill should be used when the user asks to "make a YouTube Music
  playlist", "update my playlist", "sync this CSV to a playlist", "export my
  playlists", "export my liked songs / listening history / library", "find
  karaoke versions", "fetch lyrics for these songs", or otherwise wants to
  read or modify YouTube Music playlists from CSV files.
allowed-tools:
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/search_songs.py *)
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/update_playlist.py *)
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/make_playlist.py *)
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/list_playlists.py *)
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/export_playlist.py *)
  - Bash(python ${CLAUDE_PLUGIN_ROOT}/scripts/fetch_lyrics.py *)
  - Bash(python ytm-toolkit/scripts/search_songs.py *)
  - Bash(python ytm-toolkit/scripts/update_playlist.py *)
  - Bash(python ytm-toolkit/scripts/make_playlist.py *)
  - Bash(python ytm-toolkit/scripts/list_playlists.py *)
  - Bash(python ytm-toolkit/scripts/export_playlist.py *)
  - Bash(python ytm-toolkit/scripts/fetch_lyrics.py *)
metadata:
  version: "0.1.0"
---

# YouTube Music Playlist Toolkit

CSV-driven scripts for YouTube Music, in `scripts/` within this plugin.
Prefer running these scripts over writing ad-hoc ytmusicapi code: they encode
version-scoring, review gates, and backups that ad-hoc code will not have.

All scripts require `ytmusicapi` (`pip install ytmusicapi`) and browser auth
(see README.md). They exchange data through CSVs in the working directory.

## Core workflow: desired songs -> reviewed matches -> playlist

1. Start from a CSV with `Title` and `Artist` columns (extra columns are fine).
2. `python scripts/search_songs.py songs.csv` - searches YT Music, scores up
   to 5 candidate versions per song, auto-picks confident matches, and writes
   `matches_songs.csv`. Songs flagged `REVIEW` have no pick.
3. Resolve REVIEW rows: put an `X` in the `Pick` column of the correct row.
   When acting autonomously, choose the highest-scoring row that is not a
   karaoke/cover/tribute version and note the choice to the user.
4. `python scripts/update_playlist.py matches_songs.csv "Playlist Name"` -
   creates the playlist if missing, otherwise diffs and updates it.

Use `--profile karaoke` on search_songs.py when the user wants karaoke /
backing-track versions instead of the original recordings.

## Scripts

| Script | Purpose |
|---|---|
| `search_songs.py <csv> [--profile official\|karaoke] [-o out] [--candidates N]` | Find and score version candidates; writes matches CSV |
| `update_playlist.py <matches.csv> "<name>" [--force] [--from-export]` | Create-or-update with diff, backups, and safety gate |
| `make_playlist.py <matches.csv> "<name>"` | Create-only (never touches existing playlists) |
| `list_playlists.py [-o csv]` | List library playlists (name, count, ID) |
| `export_playlist.py "<name-or-id>" \| --liked \| --history \| --library-songs \| --library-artists` | Export to CSV |
| `fetch_lyrics.py <csv> [--out-dir lyrics]` | Lyrics per song + words-per-minute summary |

## Adding a new search profile

Profiles live in the `PROFILES` dict in `scripts/search_songs.py`. Add one
when the user repeatedly wants a *kind* of version (acoustic, live, 8-bit,
instrumental) rather than hand-picking rows once. Only edit the dict - the
scoring code is generic. Keys:

- `query_suffix` - appended to every search (e.g. `" acoustic"`).
- `type_bonus` - points by result type; official recordings live in `song`
  results, fan/channel uploads in `video`.
- `artist_mode` - `"match"` (candidate artist must BE the wanted artist,
  weighted by `artist_weight`) or `"mention"` (wanted artist just appears in
  title/artist/album - right for karaoke-style rebrands).
- `keywords` - list of `(phrase, weight)`. Positive weights always apply
  when the phrase is present; negative weights apply only when the phrase
  was NOT in what the user asked for.
- `channel_bonus` - extra points when a known-good channel/brand appears.
- `missing_all_penalty` - `([markers], penalty)`: applied when NO marker
  appears, keeping wrong-kind results below the auto-pick threshold (70).

Design rule: the wanted version type should land >= 70 (auto-pick) and
everything else < 70 (flagged REVIEW), so mistakes need a human. Test with
`score_candidate()` on fabricated results before relying on a new profile.
When the plugin is installed read-only, edit the profile in the source
repo/submodule checkout, not the installed copy.

## Safety rules (important)

- `update_playlist.py` applies safe changes only. If the diff removes songs,
  swaps versions, or adds more than 10 songs (`--max-adds`) to an existing
  playlist, it changes NOTHING, writes `diff_<name>.csv`, and exits with
  code 2. (Creating a new playlist is exempt - nothing can be destroyed.)
- **Never pass `--force` unless the user has explicitly reviewed the diff or
  explicitly asked for a destructive update.** On exit code 2: show the user
  the diff summary (adds / removes / swaps) and ask before rerunning.
- A PreToolUse hook independently reviews every `--force` command against
  the conversation transcript and blocks it unless the user's intent is
  clear. If it denies a run you believed was approved, do what the denial
  reason says: show the diff, get explicit approval, rerun.
- "Swaps" in the diff mean the matches CSV picked a different version of a
  song already in the playlist (e.g. live vs studio). Do not assume the new
  version is wanted - that is exactly the case the gate exists for.
- Before any modification the script backs up the playlist to
  `backups/<name>/<timestamp>.csv` (last 3 kept). To restore one:
  `python scripts/update_playlist.py --from-export <backup.csv> "<name>" --force`.
- Never read, print, or commit `browser.json` or `headers_raw.txt` - they
  hold the user's YouTube Music session cookie.

## Reading the user's music taste

To understand listening habits, export and read CSVs rather than calling the
API ad hoc: `--history` (recent plays), `--liked`, `--library-artists`.
These are compact and safe to load into context.

## Errors

- Exit code 2 from update_playlist.py = review needed, not failure.
- 401 errors on writes while searches work = stale cookie; tell the user to
  refresh auth per README.md.
- Multiple playlists sharing a name: scripts exit and ask for a playlist ID;
  get IDs from `list_playlists.py`.
