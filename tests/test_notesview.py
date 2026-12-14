# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for reading release notes and spotting an update.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import notesview  # noqa: E402
import updater  # noqa: E402

NOTES = """EDCS 1.5.0 adds sights you can search for.

## New
- **Must-haves** for rare sights
- A longer bullet that
  wraps onto a second line
* Star bullets work too

### Details
See [the README](https://github.com/BEASTbaT/edcs#readme) and `Check more`.
---
<!-- edcs:footer -->
"""


class ParseTest(unittest.TestCase):
    def test_blocks(self):
        self.assertEqual(notesview.parse(NOTES), [
            ("para", "EDCS 1.5.0 adds sights you can search for."),
            ("h2", "New"),
            ("bullet", "**Must-haves** for rare sights"),
            ("bullet", "A longer bullet that wraps onto a second line"),
            ("bullet", "Star bullets work too"),
            ("h3", "Details"),
            ("para", "See [the README](https://github.com/BEASTbaT/edcs#readme) and "
                     "`Check more`."),
        ])

    def test_plain_text_still_shows(self):
        self.assertEqual(notesview.parse("Just one paragraph\nover two lines."),
                         [("para", "Just one paragraph over two lines.")])

    def test_spans(self):
        self.assertEqual(notesview.spans("A **bold** `code` [link](https://x.y/z) end"), [
            ("A ", "", ""), ("bold", "bold", ""), (" ", "", ""), ("code", "code", ""),
            (" ", "", ""), ("link", "link", "https://x.y/z"), (" end", "", "")])


class JustUpdatedTest(unittest.TestCase):
    def test_versions(self):
        with mock.patch.object(updater.version, "VERSION", "1.5.0"):
            self.assertTrue(updater.just_updated("1.4.3"))
            self.assertFalse(updater.just_updated("1.5.0"))
            self.assertFalse(updater.just_updated(""))          # fresh install
            self.assertFalse(updater.just_updated("1.6.0"))     # went back


if __name__ == "__main__":
    unittest.main()
