# rssdigest-cli

Collect RSS and Atom feeds into one small Markdown file. A SQLite table
remembers which items have already been reported, so the next run only
shows what is new.

## Quick start

```console
$ git clone https://github.com/innympereira/rssdigest-cli
$ cd rssdigest-cli
$ python -m src.rssdigest feeds.txt --since 24h --out digest.md
$ cat digest.md
# RSS digest

## https://notes.test/feed.xml

- 2025-02-11 — [First post](https://notes.test/first)
  A short summary from the feed.
```

Leave out `--out` to print the digest to stdout instead.

## How it works

1. `feeds.txt` lists one URL or local path per line; blank lines and `#` comments are skipped.
2. Each feed is parsed with `xml.etree.ElementTree`, so RSS `item` and Atom `entry` both work.
3. Items older than the `--since` window are dropped.
4. `digest.sqlite3` keeps a SHA-1 fingerprint of `link + title`; known fingerprints are skipped.
5. The remaining items are grouped by feed and written as Markdown.

Feeds are fetched with `urllib.request` and a 15 second timeout; local paths are read directly from disk.

## Options

| Flag | Default | Meaning |
| --- | --- | --- |
| `feeds` | required | file with one feed URL or path per line |
| `--since` | `24h` | window such as `90m`, `24h`, or `7d` |
| `--db` | `digest.sqlite3` | SQLite file used for deduplication |
| `--out` | `-` | output path; `-` writes to stdout |

Exit code `0` means the digest was written. Exit code `2` means the feed
list or the `--since` value could not be read. A single broken feed is
reported on stderr and skipped, so one dead URL does not stop the run.

## Project layout

```
src/rssdigest.py         parsing, dedupe store, rendering, CLI
tests/test_rssdigest.py  unit tests for parsing, windows, and storage
feeds.txt                sample feed list
```

## Development

```console
$ python -m unittest discover -s tests -v
```

Tests build temporary SQLite files, so they never touch your real digest store.

## Limitations

No pagination, no full-text extraction, and no conditional GET requests
yet. Items without a publication date are always kept inside the window.
