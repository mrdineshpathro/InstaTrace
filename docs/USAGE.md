# Usage

InstaTrace asks for one Instagram username, creates a TXT-only result folder and presents a fixed terminal menu. It never logs in to Instagram.

## Start

```bash
instatrace
# or
python3 main.py
```

You can also skip the username prompt:

```bash
instatrace --username example_user
```

Validate a handle before running:

- 1–30 characters
- letters, digits, periods and underscores
- no leading/trailing period and no `..`
- `@handle` and `https://www.instagram.com/handle/` are accepted

## Menu

```text
[01] Discover Instagram Profile Links
[02] Discover Instagram Post Links
[03] Discover Instagram Reel Links
[04] Discover Public Mention Links
[05] Discover Indexed Comment Links
[06] Import Authorized Liked Post Links
[07] Import Authorized Commented Post Links
[08] Run All Supported Modules
[09] View Saved Links
[10] Remove Duplicate Links
[11] Check for Updates
[12] Update InstaTrace
[00] Exit
```

- `[01]`–`[05]` use public search-engine dorks. They do not visit Instagram.
- `[06]`/`[07]` read an export you own or are authorized to use.
- `[08]` runs the five public modules in order and reports each one.
- `[09]` prints the files and their URLs from disk.
- `[10]` strips tracking parameters, drops non-Instagram lines and removes duplicate lines within each file. The same URL may intentionally appear in more than one category.
- `[11]`/`[12]` use the signed updater.

## Non-interactive mode

```bash
instatrace --username example_user --module profile --depth quick
instatrace --username example_user --module all --no-update-check
instatrace --username example_user --module comments --providers duckduckgo,bing
```

`--module` exits after one run instead of opening the menu. Add `--no-update-check` in scripts and CI.

## Result files

| File | Contents |
| --- | --- |
| `profile_links.txt` | Target profile URL(s) |
| `post_links.txt` | Posts owned by the target |
| `reel_links.txt` | Reels owned by the target |
| `mention_links.txt` | Publicly indexed posts/Reels mentioning the target |
| `liked_post_links.txt` | Authorized export: liked posts/Reels |
| `commented_post_links.txt` | Authorized export: posts/Reels commented on |
| `unverified_links.txt` | Ambiguous matches kept separate |
| `all_instagram_links.txt` | Unique union of all confirmed files |

Every file contains only canonical URLs, one per line. There is no header, timestamp, note, comment text, bio or media. On upgrade, valid v7 `all_links.txt` and `public_mentions.txt` entries are preserved and categorized.

## Authorized exports

Open the export path prompt with `[06]` or `[07]`, then provide:

- a downloaded Instagram ZIP export;
- an extracted export directory;
- or one `.json`, `.html`, `.htm`, `.txt` or `.js` file from the export.

Only `https://www.instagram.com/p/<code>/` and `/reel/<code>/` URLs are extracted. Profile URLs, comments, timestamps and media references are ignored. ZIP entries with absolute paths, `..` traversal or oversized content are skipped or rejected.

The terminal confirms authorization before reading the path. Do not import someone else's export.

## Depth and providers

| Depth | Queries per module |
| --- | --- |
| `quick` | 1 |
| `standard` | 2 |
| `deep` | 3 |

Permitted key-free providers: `duckduckgo`, `bing`, `mojeek`. Requests are rate limited per provider (default one per second) and capped by `max_hits`.

Provider responses are untrusted. A block, CAPTCHA, timeout or HTTP error is reported and that provider is not retried aggressively.

## Configuration

`config/config.json` is optional and is created once by the installer or first run. Environment variables override it; command-line flags override both. See the table in [`README.md`](../README.md#configuration).

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Completed, including a completed run with no public results |
| `1` | Update failed |
| `2` | Invalid username or configuration; missing username in a non-interactive shell |
| `130` | Interrupted with Ctrl+C |
