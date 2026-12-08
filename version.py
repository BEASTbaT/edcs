# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""App identity and version. The release workflow reads VERSION from here and
tags the release v<VERSION>, so bump it before running a release."""

APP_NAME = "EDCS"
APP_FULL_NAME = "Elite Dangerous Colonization Scout"
VERSION = "1.3.0"

# Public repo that holds the source and the built releases; the updater reads
# its latest release.
RELEASES_REPO = "BEASTbaT/edcs"
RELEASES_PAGE = f"https://github.com/{RELEASES_REPO}/releases/latest"

# Release asset names. Fixed (no version in them) so a link to
# releases/latest/download/<name> always gets the newest build.
WINDOWS_ASSET = "EDCS-windows-x64.exe"
LINUX_ASSET = "EDCS-linux-x86_64.AppImage"
CHECKSUMS_ASSET = "SHA256SUMS"
