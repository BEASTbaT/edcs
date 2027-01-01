# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline checks that the licence files and notices stay in place.

Run from the project root:  python3 -m unittest discover tests
"""

import glob
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")]

import about  # noqa: E402
import make_notices  # noqa: E402
import make_version_info  # noqa: E402
import version  # noqa: E402


class LicensingTest(unittest.TestCase):
    def test_licence_is_gpl3(self):
        with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)
        self.assertIn("Version 3, 29 June 2007", text)

    def test_every_source_file_has_a_licence_header(self):
        files = [path for folder in ("src", "tools", "tests") for kind in ("*.py", "*.sh")
                 for path in glob.glob(os.path.join(ROOT, folder, kind))]
        self.assertGreater(len(files), 50)   # the folders are where we think
        missing = []
        for path in files:
            with open(path, encoding="utf-8") as fh:
                head = fh.read(400)
            if "SPDX-License-Identifier: GPL-3.0-or-later" not in head:
                missing.append(os.path.relpath(path, ROOT))
        self.assertEqual(missing, [])

    def test_about_shows_notice_and_licence(self):
        text = about.licence_text()
        self.assertIn("Copyright (C) 2026 BEASTbaT", text)
        self.assertIn("section 7", text)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)

    def test_third_party_notices_cover_tcl_tk_and_python(self):
        text = make_notices.render()
        for word in ("Python", "--- Tcl ---", "--- Tk ---", "verbatim"):
            self.assertIn(word, text)

    def test_exe_details_follow_version(self):
        info = make_version_info.render()
        self.assertIn(f"StringStruct('ProductName', '{version.APP_NAME}')", info)
        self.assertIn(f"StringStruct('ProductVersion', '{version.VERSION}')", info)


if __name__ == "__main__":
    unittest.main()
