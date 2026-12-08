# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Offline tests for the plain-language network error messages.

Run from the project root:  python3 -m unittest discover tests
"""

import os
import sys
import unittest

import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import neterrors  # noqa: E402


def blocked_send() -> requests.ConnectionError:
    """What Windows gave on a user's PC when a firewall cut off EDCS."""
    return requests.ConnectionError(
        ProtocolError("Connection aborted.", PermissionError(13, "Permission denied")))


def blocked_connect() -> requests.ConnectionError:
    err = OSError(13, "An attempt was made to access a socket in a way forbidden")
    err.winerror = 10013
    inner = NewConnectionError(None, f"Failed to establish a new connection: {err}")
    inner.__cause__ = err
    return requests.ConnectionError(MaxRetryError(None, "/api", inner))


class ExplainTest(unittest.TestCase):
    def test_blocked_while_sending(self):
        summary, advice = neterrors.explain(blocked_send())
        self.assertIn("blocked EDCS from connecting to Spansh", summary)
        self.assertIn("firewall or antivirus", advice)

    def test_blocked_while_connecting(self):
        summary, _ = neterrors.explain(blocked_connect())
        self.assertIn("blocked EDCS", summary)

    def test_message_keeps_details(self):
        msg = neterrors.message(blocked_send(), "GitHub")
        self.assertIn("connecting to GitHub", msg)
        self.assertIn("Details: ConnectionError", msg)

    def test_timeout(self):
        self.assertIn("didn't answer in time",
                      neterrors.short(requests.ReadTimeout("read timed out")))

    def test_offline(self):
        err = requests.ConnectionError(
            MaxRetryError(None, "/api", NewConnectionError(None, "Name or service not known")))
        self.assertEqual(neterrors.short(err), "Couldn't reach Spansh.")

    def test_file_permission_error_is_not_a_network_block(self):
        err = PermissionError(13, "Permission denied", "timings.json")
        self.assertNotIn("blocked", neterrors.message(err))
        self.assertTrue(neterrors.message(err).startswith("PermissionError"))

    def test_other_errors_pass_through(self):
        self.assertEqual(neterrors.message(ValueError("bad")), "ValueError: bad")


if __name__ == "__main__":
    unittest.main()
