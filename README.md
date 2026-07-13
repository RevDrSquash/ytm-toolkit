# ytm-toolkit

CSV-driven YouTube Music playlist toolkit, packaged as a Claude Code /
Cowork plugin. Built on [ytmusicapi](https://github.com/sigma67/ytmusicapi)
(unofficial API — see Caveats).

The core idea: **desired playlist CSV → reviewed matches CSV → playlist**.
Search results are scored deterministically so the right *version* of each
song gets picked (no karaoke covers when you wanted the original — or only
karaoke versions when you didn't), and every destructive playlist change is
gated behind a review step and an automatic backup.

## Setup

1. `pip install ytmusicapi`
2. Auth (one-time): log into [music.youtube.com](https://music.youtube.com),
   open DevTools → Network → filter `browse` → click a POST request →
   right-click → Copy request headers. Save the paste as `headers_raw.txt`
   using a text editor (terminal pastes get truncated) in one of the
   locations below. The first script you run converts it into a sanitized
   `browser.json` automatically.

Auth file locations, first hit wins:

1. `$YTM_TOOLKIT_AUTH` — full path to a `browser.json`
2. `~/.config/ytm-toolkit/browser.json` (recommended)
3. `./browser.json` — the working directory

**Never commit `browser.json` or `headers_raw.txt`** — they contain your
YouTube Music session cookie. This repo's `.gitignore` covers both, but
they're your cookies; treat them like a password.

## Scripts

All in `scripts/`, all CSV-in/CSV-out, all safe to allowlist (see below).

### search_songs.py — find and score versions

```
python scripts/search_songs.py songs.csv [--profile official|karaoke] [--candidates 5]
```

Input: any CSV with `Title` and `Artist` columns. Output:
`matches_<name>.csv` with up to 5 scored candidates per song. Confident top
matches are auto-picked (`Pick = X`); ambiguous ones are flagged `REVIEW`
with no pick. Open the file, put an `X` on the row you want (or paste any
videoId into a row), and move on.

Profiles decide what "right version" means: `official` (default) penalizes
karaoke/cover/tribute/live/remix versions; `karaoke` inverts that — it
boosts karaoke and backing-track versions (Sing King, KaraFun, etc.) so you
can build lyric-free singalong playlists from the same input CSV.

Profiles are plain data — a dict in `search_songs.py` (query suffix, keyword
weights, channel bonuses, artist-matching mode). Adding an "acoustic" or
"live" profile is a ~15-line edit; the `ytm-playlists` skill documents each
field and the design rule (wanted kind ≥ 70 auto-pick threshold, everything
else below it).

### update_playlist.py — create or update, safely

```
python scripts/update_playlist.py matches_songs.csv "My Playlist" [--force]
```

- Playlist doesn't exist → created with the picked songs (creation is
  exempt from the add limit — nothing can be destroyed).
- Playlist exists → diffed against the picks. Safe changes (≤10 adds,
  nothing removed) apply immediately. Removes, version swaps, or >10 adds
  (`--max-adds` to adjust) write `diff_<name>.csv` and exit with code 2
  **without changing anything**; rerun with `--force` to apply.
- Before any modification, the current playlist is exported to
  `backups/<name>/<timestamp>.csv` (newest 3 kept). Restore with
  `--from-export backups/<name>/<stamp>.csv "<name>" --force`.

A "swap" is a removed+added pair that looks like the same song — i.e. the
search picked a different version than what's in the playlist. Swaps always
require `--force`, because silently replacing a version you chose on purpose
is the most predictable failure mode.

### The rest

| Script | Purpose |
|---|---|
| `make_playlist.py <matches.csv> "<name>"` | Create-only; never touches existing playlists |
| `list_playlists.py [-o csv]` | Your playlists: name, song count, ID |
| `export_playlist.py "<name-or-id>"` | Playlist → CSV (round-trips into update/search/lyrics) |
| `export_playlist.py --liked / --history / --library-songs / --library-artists` | Library exports for taste analysis |
| `fetch_lyrics.py <csv> [--out-dir lyrics]` | Lyrics text files + words-per-minute summary CSV |

## Using with Claude Code

The `ytm-playlists` skill teaches Claude the workflow and the safety rules
(never `--force` without explicit user sign-off, treat exit code 2 as
"review needed", never print auth files).

The skill's `allowed-tools` frontmatter pre-approves the six scripts while
the skill is active — no `python *` blanket grant needed. Skill frontmatter
can only *allow*, so two rules belong in your `settings.json`, where ask and
deny rules take precedence over any allow (including the skill's):

```json
{
  "permissions": {
    "ask": [
      "Bash(* --force*)"
    ],
    "deny": [
      "Read(*browser.json)",
      "Read(*headers_raw.txt)"
    ]
  }
}
```

With this in place, routine runs (search, exports, safe updates) go through
without prompting; any command containing `--force` stops for your explicit
approval; and the auth files are never readable by the agent. The skill's
allow patterns cover both the installed-plugin path (`${CLAUDE_PLUGIN_ROOT}`)
and a `ytm-toolkit/` submodule checkout — adjust or add patterns if your
checkout lives elsewhere.

### The --force review hook

The plugin also ships a `PreToolUse` hook (`hooks/hooks.json`) that fires on
Bash commands matching `*update_playlist.py* --force*` (the filter is
best-effort and fails open toward review on unusual command shapes). It
spawns a small review agent (agent-type hooks are experimental in Claude
Code) that reads the recent conversation transcript and the pending
`diff_<name>.csv`, then:

- **allows** the run only when the *user* clearly and recently asked for
  this destructive change (approved the diff, asked to remove/replace
  songs);
- **denies** it otherwise — with a reason instructing Claude to show you
  the diff and get explicit approval first;
- **defers** to the normal permission flow if the command turns out not to
  be a real `update_playlist.py --force` invocation.

How this composes with the settings rules: ask/deny rules are evaluated
regardless of hook decisions, so a hook **allow does not skip** the
`Bash(* --force*)` ask prompt. With both in place you get two independent
gates — the agent pre-screens (unclear requests are denied before you're
even prompted), and you still confirm the survivors. If you'd rather let
clearly-approved updates run without a prompt, drop the `ask` rule and rely
on the hook alone — but remember hooks can be disabled wholesale
(`disableAllHooks`), so the ask rule is the sturdier backstop.

## Caveats

- ytmusicapi is unofficial. When YouTube changes internals, things break
  until `pip install -U ytmusicapi`. All API access is concentrated in
  `scripts/ytm_common.py` and thin call sites, so fixes are localized.
- Playlist ordering isn't managed: new songs are appended.
- `--history` returns only what the YT Music history page shows (roughly the
  last couple hundred plays, coarse timestamps).
- Duplicate playlist names are allowed by YT Music; scripts stop and ask for
  a playlist ID when a name is ambiguous.

## License

MIT
