"""Build a compact Markdown digest from RSS and Atom feeds."""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ATOM = "{http://www.w3.org/2005/Atom}"
DEFAULT_DB = "digest.sqlite3"
DATE_FORMATS = ("%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S")


@dataclass(frozen=True)
class Item:
    feed: str
    title: str
    link: str
    published: datetime | None
    summary: str

    @property
    def fingerprint(self) -> str:
        basis = f"{self.link}|{self.title}".encode("utf-8")
        return hashlib.sha1(basis).hexdigest()


def parse_since(value: str) -> timedelta:
    units = {"m": "minutes", "h": "hours", "d": "days"}
    text = value.strip().lower()
    if len(text) < 2 or text[-1] not in units:
        raise ValueError(f"bad --since value: {value!r}")
    amount = int(text[:-1])
    if amount <= 0:
        raise ValueError("--since must be a positive number")
    return timedelta(**{units[text[-1]]: amount})


def _text(node: ET.Element, path: str, default: str = "") -> str:
    found = node.find(path)
    if found is None or found.text is None:
        return default
    return " ".join(found.text.split())


def _parse_date(raw: str) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    try:
        return datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def parse_feed(text: str, feed_name: str) -> list[Item]:
    root = ET.fromstring(text)
    items: list[Item] = []
    for node in root.iter("item"):
        items.append(
            Item(
                feed=feed_name,
                title=_text(node, "title", "(untitled)"),
                link=_text(node, "link"),
                published=_parse_date(_text(node, "pubDate")),
                summary=_text(node, "description"),
            )
        )
    for node in root.iter(f"{ATOM}entry"):
        link_node = node.find(f"{ATOM}link")
        href = link_node.get("href", "") if link_node is not None else ""
        raw_date = _text(node, f"{ATOM}updated") or _text(node, f"{ATOM}published")
        items.append(
            Item(
                feed=feed_name,
                title=_text(node, f"{ATOM}title", "(untitled)"),
                link=href,
                published=_parse_date(raw_date),
                summary=_text(node, f"{ATOM}summary"),
            )
        )
    return items


def within_window(items: list[Item], window: timedelta, now: datetime | None = None) -> list[Item]:
    cutoff = (now or datetime.now(timezone.utc)) - window
    kept: list[Item] = []
    for item in items:
        if item.published is None:
            kept.append(item)
            continue
        published = item.published
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if published >= cutoff:
            kept.append(item)
    return kept


class SeenStore:
    def __init__(self, path: str | Path) -> None:
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS seen ("
            "fingerprint TEXT PRIMARY KEY, feed TEXT NOT NULL, "
            "title TEXT NOT NULL, seen_at TEXT NOT NULL)"
        )
        self.conn.commit()

    def filter_new(self, items: list[Item]) -> list[Item]:
        fresh: list[Item] = []
        for item in items:
            row = self.conn.execute(
                "SELECT 1 FROM seen WHERE fingerprint = ?", (item.fingerprint,)
            ).fetchone()
            if row is None:
                fresh.append(item)
        return fresh

    def mark(self, items: list[Item]) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows = [(item.fingerprint, item.feed, item.title, now) for item in items]
        self.conn.executemany(
            "INSERT OR IGNORE INTO seen (fingerprint, feed, title, seen_at) VALUES (?, ?, ?, ?)",
            rows,
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def render_digest(items: list[Item], title: str = "RSS digest") -> str:
    lines = [f"# {title}", ""]
    if not items:
        lines.append("_No new items._")
        return "\n".join(lines) + "\n"
    grouped: dict[str, list[Item]] = {}
    for item in items:
        grouped.setdefault(item.feed, []).append(item)
    for feed in sorted(grouped):
        lines.append(f"## {feed}")
        lines.append("")
        ordered = sorted(
            grouped[feed],
            key=lambda entry: entry.published or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        for item in ordered:
            stamp = item.published.strftime("%Y-%m-%d") if item.published else "undated"
            label = f"[{item.title}]({item.link})" if item.link else item.title
            lines.append(f"- {stamp} \u2014 {label}")
            if item.summary:
                lines.append(f"  {item.summary[:180]}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def read_feed_list(path: str | Path) -> list[str]:
    entries: list[str] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            entries.append(line)
    return entries


def load_feed_text(source: str) -> str:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=15) as response:
            return response.read().decode("utf-8", "replace")
    return Path(source).read_text(encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rssdigest",
        description="Collect RSS and Atom feeds into a Markdown digest.",
    )
    parser.add_argument("feeds", help="file listing one feed URL or path per line")
    parser.add_argument("--since", default="24h", help="time window such as 90m, 24h, or 7d")
    parser.add_argument("--db", default=DEFAULT_DB, help="sqlite file used for deduplication")
    parser.add_argument("--out", default="-", help="output path, - writes to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        window = parse_since(args.since)
    except ValueError as exc:
        print(f"rssdigest: {exc}", file=sys.stderr)
        return 2
    try:
        sources = read_feed_list(args.feeds)
    except OSError as exc:
        print(f"rssdigest: cannot read feed list: {exc}", file=sys.stderr)
        return 2
    store = SeenStore(args.db)
    collected: list[Item] = []
    try:
        for source in sources:
            try:
                parsed = parse_feed(load_feed_text(source), source)
            except (OSError, ET.ParseError) as exc:
                print(f"rssdigest: skipping {source}: {exc}", file=sys.stderr)
                continue
            collected.extend(within_window(store.filter_new(parsed), window))
        digest = render_digest(collected)
        store.mark(collected)
    finally:
        store.close()
    if args.out == "-":
        sys.stdout.write(digest)
    else:
        Path(args.out).write_text(digest, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
