# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Where the files shipped with EDCS are: assets, licences and notices."""
import os
import sys

# A build unpacks them to sys._MEIPASS; from source they're in the folder above src.
ROOT = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def bundled(*parts: str) -> str:
    return os.path.join(ROOT, *parts)
