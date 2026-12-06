#!/usr/bin/env python3
"""Offline unit tests for seomachine's Unbrowse-only module."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data_sources"))
from modules.unbrowse_client import extract_organic_results, _normalize_domain  # noqa: E402


class TestSeomachineUnbrowse(unittest.TestCase):
    def test_normalize_domain(self):
        self.assertEqual(_normalize_domain("https://www.Rust-Lang.org/en-US"), "rust-lang.org")

    def test_extract_organic_handles_goto_breadcrumbs(self):
        rows = extract_organic_results({
            "links": [
                {
                    "text": "Rust Programming Language Rust Programming Language https://www.rust-lang.org › en-US",
                    "url": "https://www.google.com/goto?url=CAES1",
                },
                {"text": "Read more", "url": "https://www.google.com/goto?url=CAES2"},
                {
                    "text": "Rust Reddit · r/rust 400K+ followers",
                    "url": "https://www.google.com/goto?url=CAES3",
                },
            ]
        })
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["url"], "https://www.rust-lang.org/en-US")
        self.assertEqual(rows[1]["url"], "https://www.reddit.com/r/rust")


if __name__ == "__main__":
    unittest.main()
