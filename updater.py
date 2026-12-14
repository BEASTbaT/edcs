# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Self-update from the public GitHub releases repo.

check() asks GitHub for the latest release and compares its tag with VERSION.
install() downloads the build for this platform, checks it against the
release's SHA256SUMS, swaps it in place of the running file and starts it.

Only packaged builds can replace themselves:
  * Windows one-file exe: a running exe can be renamed but not overwritten,
    so the old one is moved aside to <name>.old (deleted on the next start)
    and the new one takes its name.
  * Linux AppImage: the runtime sets $APPIMAGE to the file's path; replacing
    that path is safe while it runs because the old file stays open.
Running from source only reports the update and links to the release page.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

import requests

import version

API_URL = f"https://api.github.com/repos/{version.RELEASES_REPO}/releases/latest"
TIMEOUT = 15


class UpdateError(Exception):
    pass


@dataclass
class Release:
    version: str
    notes: str
    page: str
    assets: dict[str, str]  # name -> download URL


def parse_version(text: str) -> tuple[int, ...]:
    text = text.strip().lstrip("vV")
    parts = []
    for piece in text.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(candidate: str, current: str = version.VERSION) -> bool:
    return parse_version(candidate) > parse_version(current)


def installed_file() -> str | None:
    """Path of the file an update should replace, or None when running from
    source (or anything else that can't replace itself)."""
    if not getattr(sys, "frozen", False):
        return None
    if sys.platform == "win32":
        return sys.executable
    appimage = os.environ.get("APPIMAGE")
    return appimage if appimage and os.path.isfile(appimage) else None


def asset_name() -> str | None:
    if sys.platform == "win32":
        return version.WINDOWS_ASSET
    if sys.platform.startswith("linux"):
        return version.LINUX_ASSET
    return None


def can_self_update() -> bool:
    return installed_file() is not None and asset_name() is not None


FOOTER_MARKER = "<!-- edcs:footer -->"


def release_notes(body: str) -> str:
    """The "what's new" part of a release body. Releases end with links to
    the privacy policy and licence after FOOTER_MARKER, which the
    update prompt doesn't need."""
    return body.split(FOOTER_MARKER, 1)[0].strip()


def notes_for(ver: str) -> str | None:
    """The release notes of version ``ver``, for "What's new" after an
    update; None if GitHub has no such release. Raises on network trouble."""
    resp = requests.get(f"https://api.github.com/repos/{version.RELEASES_REPO}"
                        f"/releases/tags/v{ver}", timeout=TIMEOUT,
                        headers={"Accept": "application/vnd.github+json",
                                 "User-Agent": f"{version.APP_NAME}/{version.VERSION}"})
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return release_notes(resp.json().get("body") or "")


def just_updated(previous: str) -> bool:
    """Whether this build is newer than the one that last ran."""
    return bool(previous) and is_newer(version.VERSION, previous)


def check() -> Release | None:
    """The latest release if it is newer than this build, else None.
    Raises on network trouble; callers treat that as 'no update'."""
    resp = requests.get(API_URL, timeout=TIMEOUT,
                        headers={"Accept": "application/vnd.github+json",
                                 "User-Agent": f"{version.APP_NAME}/{version.VERSION}"})
    if resp.status_code == 404:
        return None  # no releases published yet
    resp.raise_for_status()
    data = resp.json()
    tag = data.get("tag_name", "")
    if not tag or data.get("draft") or data.get("prerelease") or not is_newer(tag):
        return None
    return Release(
        version=tag.lstrip("vV"),
        notes=release_notes(data.get("body") or ""),
        page=data.get("html_url") or version.RELEASES_PAGE,
        assets={a["name"]: a["browser_download_url"] for a in data.get("assets", [])},
    )


def _expected_hash(release: Release, name: str) -> str:
    url = release.assets.get(version.CHECKSUMS_ASSET)
    if not url:
        raise UpdateError("The release has no checksum file, so the download "
                          "can't be verified.")
    resp = requests.get(url, timeout=TIMEOUT)
    resp.raise_for_status()
    for line in resp.text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    raise UpdateError(f"{name} is missing from the release's checksum file.")


def cleanup_previous() -> None:
    """Delete the exe left behind by a Windows update. Safe to call always."""
    target = installed_file()
    if target and sys.platform == "win32":
        try:
            os.remove(target + ".old")
        except OSError:
            pass


def install(release: Release,
            progress: Callable[[int, int], None] | None = None) -> str:
    """Download, verify and swap in the new build. Returns the path to start.
    The caller should save its state, call relaunch() and exit."""
    target = installed_file()
    name = asset_name()
    if not target or not name:
        raise UpdateError("This copy can't update itself; download the new "
                          "version from the release page.")
    url = release.assets.get(name)
    if not url:
        raise UpdateError(f"The release doesn't include {name}.")
    expected = _expected_hash(release, name)

    staged = target + ".new"
    digest = hashlib.sha256()
    try:
        with requests.get(url, stream=True, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(staged, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=256 * 1024):
                    fh.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except PermissionError as exc:
        raise UpdateError(f"Can't write next to {target} ({exc.strerror}). Move "
                          "the app to a folder you own, or update by hand.") from exc

    if digest.hexdigest() != expected:
        os.remove(staged)
        raise UpdateError("The download didn't match the release checksum, so "
                          "it was thrown away. Try again later.")

    if sys.platform == "win32":
        old = target + ".old"
        try:
            os.remove(old)
        except OSError:
            pass
        os.replace(target, old)
        try:
            os.replace(staged, target)
        except OSError:
            os.replace(old, target)  # put the working copy back
            raise
    else:
        os.chmod(staged, 0o755)
        os.replace(staged, target)
    return target


def relaunch(path: str) -> None:
    """Start the new build as a separate process."""
    env = dict(os.environ)
    # PyInstaller points LD_LIBRARY_PATH at its own bundle; the new copy
    # must start with the user's original environment.
    for var in ("LD_LIBRARY_PATH",):
        orig = env.pop(var + "_ORIG", None)
        if orig is not None:
            env[var] = orig
        else:
            env.pop(var, None)
    # Without this a PyInstaller build started from another one treats itself
    # as that one's child and reuses its unpacked files (PyInstaller >= 6.9).
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([path], env=env, creationflags=flags, close_fds=True)
    else:
        subprocess.Popen([path], env=env, start_new_session=True, close_fds=True)
