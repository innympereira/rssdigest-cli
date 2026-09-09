import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.rssdigest import (
    Item,
    SeenStore,
    parse_feed,
    parse_since,
    render_digest,
    within_window,
)

RSS_DOC = """<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <title>Notes</title>
    <item>
      <title>First post</title>
      <link>https://notes.test/first</link>
      <pubDate>Tue, 11 Feb 2025 09:00:00 +0000</pubDate>
      <description>Short summary.</description>
    </item>
  </channel>
</rss>
"""

ATOM_DOC = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom notes</title>
  <entry>
    <title>Atom entry</title>
    <link href="https://notes.test/atom-entry" />
    <updated>2025-02-10T08:30:00Z</updated>
    <summary>Atom summary.</summary>
  </entry>
</feed>
"""


class ParseSinceTest(unittest.TestCase):
    def test_hours(self):
        self.assertEqual(parse_since("24h"), timedelta(hours=24))

    def test_days(self):
        self.assertEqual(parse_since("7d"), timedelta(days=7))

    def test_rejects_missing_unit(self):
        with self.assertRaises(ValueError):
            parse_since("24")

    def test_rejects_zero(self):
        with self.assertRaises(ValueError):
            parse_since("0h")


class ParseFeedTest(unittest.TestCase):
    def test_rss_item(self):
        items = parse_feed(RSS_DOC, "notes.test/feed.xml")
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.title, "First post")
        self.assertEqual(item.link, "https://notes.test/first")
        self.assertEqual(item.published.year, 2025)

    def test_atom_entry(self):
        items = parse_feed(ATOM_DOC, "notes.test/atom.xml")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Atom entry")
        self.assertEqual(items[0].link, "https://notes.test/atom-entry")

    def test_broken_xml_raises(self):
        with self.assertRaises(ET.ParseError):
            parse_feed("<rss>", "broken")


class WindowTest(unittest.TestCase):
    def test_old_items_are_dropped(self):
        now = datetime(2025, 2, 12, tzinfo=timezone.utc)
        old = Item("f", "old", "https://notes.test/old", now - timedelta(days=3), "")
        new = Item("f", "new", "https://notes.test/new", now - timedelta(hours=2), "")
        kept = within_window([old, new], timedelta(days=1), now=now)
        self.assertEqual([item.title for item in kept], ["new"])

    def test_undated_items_are_kept(self):
        kept = within_window([Item("f", "t", "", None, "")], timedelta(hours=1))
        self.assertEqual(len(kept), 1)


class SeenStoreTest(unittest.TestCase):
    def test_fingerprints_are_remembered(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SeenStore(Path(tmp) / "seen.sqlite3")
            try:
                item = Item("f", "Title", "https://notes.test/a", None, "")
                self.assertEqual(len(store.filter_new([item])), 1)
                store.mark([item])
                self.assertEqual(store.filter_new([item]), [])
            finally:
                store.close()


class RenderTest(unittest.TestCase):
    def test_empty_digest(self):
        self.assertIn("No new items", render_digest([]))

    def test_links_are_rendered(self):
        item = Item(
            "notes.test",
            "Hello",
            "https://notes.test/hello",
            datetime(2025, 2, 11, tzinfo=timezone.utc),
            "Body",
        )
        out = render_digest([item])
        self.assertIn("## notes.test", out)
        self.assertIn("[Hello](https://notes.test/hello)", out)


if __name__ == "__main__":
    unittest.main()
