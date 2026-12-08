# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Write a PyInstaller version-info file for the Windows exe.

Windows shows these details under Properties > Details, and antivirus tools
treat an exe with a product name, publisher and version as less suspicious
than a bare one. Values come from version.py so they follow each release. SignPath's
signing rules check ProductName against the project name ("EDCS") and
ProductVersion against the release version.

    python make_version_info.py build/version_info.txt
"""

from __future__ import annotations

import os
import sys

import version

TEMPLATE = """\
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={nums},
    prodvers={nums},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', {publisher!r}),
        StringStruct('FileDescription', {full!r}),
        StringStruct('FileVersion', {ver!r}),
        StringStruct('InternalName', {name!r}),
        StringStruct('LegalCopyright', {copyright!r}),
        StringStruct('OriginalFilename', {asset!r}),
        StringStruct('ProductName', {name!r}),
        StringStruct('ProductVersion', {ver!r}),
        StringStruct('Comments', {home!r})
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def render() -> str:
    parts = [int(p) for p in version.VERSION.split(".")[:4]]
    nums = tuple(parts + [0] * (4 - len(parts)))
    publisher = version.RELEASES_REPO.split("/")[0]
    return TEMPLATE.format(
        nums=nums, ver=version.VERSION, name=version.APP_NAME,
        full=version.APP_FULL_NAME, publisher=publisher,
        copyright=f"Copyright (C) 2026 {publisher}. GPL-3.0-or-later",
        asset=version.WINDOWS_ASSET,
        home=f"https://github.com/{version.RELEASES_REPO}")


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else "build/version_info.txt"
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(render())
    print(f"wrote {out} for {version.APP_NAME} {version.VERSION}")


if __name__ == "__main__":
    main()
