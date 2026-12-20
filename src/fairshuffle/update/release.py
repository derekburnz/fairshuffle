"""Asks GitHub for FairShuffle's newest release and says whether it is newer than this copy.

One unauthenticated GET to api.github.com/repos/derekburnz/fairshuffle/releases/latest, which
returns the newest published release and never a pre-release or a draft (GitHub REST docs,
checked 2026-12-20). The request carries no token, no cookie and nothing about the user: only a
User-Agent naming FairShuffle and its version, which GitHub requires. GitHub allows 60 such
requests an hour from one address, far more than a check button or a daily check needs.

Everything in the reply is treated as untrusted: the tag must be a plain vX.Y.Z, the installer
must be the one asset named FairShuffle-X.Y.Z-setup.exe at a GitHub download address, and its
SHA-256 must be a 64 digit hex string. Anything else counts as "no update found" and is logged
without quoting the reply.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import requests

from fairshuffle import __version__

OWNER_REPO = "derekburnz/fairshuffle"
LATEST_URL = f"https://api.github.com/repos/{OWNER_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{OWNER_REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{OWNER_REPO}/releases/download/"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2026-03-10",
    "User-Agent": f"FairShuffle/{__version__}",
}
TIMEOUT = (5, 15)  # seconds to connect, then to wait for the reply
MAX_INSTALLER_BYTES = 300_000_000  # the 1.0.1 installer is about 33 MB
MAX_REPLY_BYTES = 2_000_000

_TAG = re.compile(r"v(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
_SHA256 = re.compile(r"[0-9a-f]{64}")

log = logging.getLogger(__name__)


def no_auth(request: requests.PreparedRequest) -> requests.PreparedRequest:
    """Send no credentials, so requests never reads a github.com login from a ~/.netrc file."""
    return request


class UpdateCheckFailed(Exception):
    """GitHub couldn't be reached or gave an unusable reply. The message is for the user."""


@dataclass(frozen=True, slots=True)
class Release:
    version: str  # "1.2.0", without the v
    page_url: str  # the release's page on github.com
    installer_url: str  # FairShuffle-<version>-setup.exe on github.com
    installer_size: int
    installer_sha256: str | None  # GitHub's digest of the file, when the reply has one
    checksum_url: str | None  # the .sha256 file the release workflow publishes beside it


@dataclass(frozen=True, slots=True)
class CheckResult:
    current: str
    latest: Release | None  # None when GitHub has no usable release

    @property
    def newer(self) -> bool:
        return self.latest is not None and parse_version(self.latest.version) > parse_version(
            self.current
        )


def parse_version(text: str) -> tuple[int, int, int]:
    """(1, 2, 0) for "1.2.0" or "v1.2.0". ValueError for anything else."""
    match = _TAG.fullmatch(text if text.startswith("v") else f"v{text}")
    if match is None:
        raise ValueError("not a version")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def check(session: requests.Session | None = None, current: str = __version__) -> CheckResult:
    """Ask GitHub for the newest release. Raises UpdateCheckFailed when it can't be read."""
    http = session or requests.Session()
    try:
        reply = http.get(
            LATEST_URL, headers=HEADERS, timeout=TIMEOUT, allow_redirects=False, auth=no_auth
        )
    except (requests.RequestException, ValueError) as error:  # ValueError: a malformed redirect
        log.warning("Update check: GitHub couldn't be reached (%s)", type(error).__name__)
        raise UpdateCheckFailed(
            "FairShuffle couldn't reach GitHub. Check your internet connection and try again."
        ) from None
    if reply.status_code == 404:
        return CheckResult(current, None)  # no full release published yet
    if reply.status_code in (403, 429):
        log.warning("Update check: GitHub refused (HTTP %d)", reply.status_code)
        raise UpdateCheckFailed("GitHub is busy right now. Try again in an hour.")
    if reply.status_code != 200 or len(reply.content) > MAX_REPLY_BYTES:
        log.warning("Update check: unexpected reply (HTTP %d)", reply.status_code)
        raise UpdateCheckFailed("GitHub gave an unexpected answer. Try again later.")
    try:
        data: Any = reply.json()
    except ValueError:
        log.warning("Update check: the reply wasn't JSON")
        raise UpdateCheckFailed("GitHub gave an unexpected answer. Try again later.") from None
    return CheckResult(current, read_release(data))


def read_release(data: Any) -> Release | None:
    """The release in GitHub's reply, or None when it isn't one FairShuffle can install."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag, str) or _TAG.fullmatch(tag) is None:
        log.warning("Update check: the newest release has an unexpected tag")
        return None
    version = tag[1:]
    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    installer_name = f"FairShuffle-{version}-setup.exe"
    installer = _asset(assets, installer_name)
    checksum = _asset(assets, f"{installer_name}.sha256")
    if installer is None:
        log.warning("Update check: release %s has no installer", version)
        return None
    url = _download_url(installer, tag)
    size = installer.get("size")
    if url is None or not isinstance(size, int) or not 0 < size <= MAX_INSTALLER_BYTES:
        log.warning("Update check: release %s has an unusable installer entry", version)
        return None
    return Release(
        version=version,
        page_url=f"https://github.com/{OWNER_REPO}/releases/tag/{tag}",
        installer_url=url,
        installer_size=size,
        installer_sha256=_digest(installer),
        checksum_url=None if checksum is None else _download_url(checksum, tag),
    )


def _asset(assets: list[Any], name: str) -> dict[str, Any] | None:
    found = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    return found[0] if len(found) == 1 else None


def _download_url(asset: dict[str, Any], tag: str) -> str | None:
    """The asset's address, only when it is the plain GitHub download link for this release."""
    url = asset.get("browser_download_url")
    expected = f"{DOWNLOAD_PREFIX}{tag}/{asset.get('name')}"
    if url != expected or urlsplit(url).hostname != "github.com":
        return None
    return url


def _digest(asset: dict[str, Any]) -> str | None:
    digest = asset.get("digest")
    if isinstance(digest, str) and digest.startswith("sha256:"):
        value = digest.removeprefix("sha256:").lower()
        if _SHA256.fullmatch(value):
            return value
    return None


def read_checksum_file(text: str, file_name: str) -> str | None:
    """The hash from a .sha256 file the release workflow wrote: "<hex>  <file name>"."""
    parts = text.strip().split()
    if len(parts) == 2 and parts[1] == file_name and _SHA256.fullmatch(parts[0].lower()):
        return parts[0].lower()
    return None
