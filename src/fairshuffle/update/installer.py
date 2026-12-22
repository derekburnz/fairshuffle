"""Downloads a newer FairShuffle installer, checks it and starts it (V1-4).

The installer comes only from this repo's GitHub release. Its address and every redirect must
be https on GitHub's own download hosts, its size must match the release, and its SHA-256 must
match GitHub's digest of the file (or, for a release without one, the .sha256 file the release
workflow publishes). The file is written as .part and only renamed to .exe once it checks out,
so a cut-off or altered download is never run.

The installer is the same per-user Inno Setup installer people download by hand. It runs with
/SILENT (a progress window only, no wizard and no admin prompt), closes the running FairShuffle
through Windows' Restart Manager, installs over it and, because of /RELAUNCH=1, starts the new
FairShuffle when it finishes (packaging/fairshuffle.iss).

Only a copy that the installer put on this PC updates itself: a portable zip copy or a run from
source would end up beside a second, installed copy, so those get the release page instead.
"""

from __future__ import annotations

import hashlib
import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

from fairshuffle.storage.paths import local_data_dir
from fairshuffle.update.release import HEADERS, TIMEOUT, Release, no_auth, read_checksum_file

ALLOWED_HOSTS = frozenset(
    {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
)
MAX_REDIRECTS = 5
CHUNK = 256 * 1024
MAX_CHECKSUM_BYTES = 1_000
INSTALLER_ARGS = (
    "/SILENT",  # progress window only: no wizard pages
    "/SP-",  # no "This will install..." question first
    "/SUPPRESSMSGBOXES",
    "/NORESTART",
    "/CLOSEAPPLICATIONS",  # Restart Manager closes the running FairShuffle
    "/RELAUNCH=1",  # read by fairshuffle.iss: start the new copy when done
)
UNINSTALLER = "unins000.exe"  # Inno Setup puts it beside the app it installed
# Windows' error when an Application Control policy, such as Smart App Control, refuses a file
# ("An Application Control policy has blocked this file"). Smart App Control has no per-app
# exception and lets an unknown app run only when it is code signed.
APP_CONTROL_BLOCKED = 4551
SMART_APP_CONTROL = (
    "Windows' Smart App Control blocked the installer because FairShuffle isn't code signed yet, "
    "and it blocks a downloaded copy too. To update, turn Smart App Control off in Windows "
    "Security > App & browser control, press Update now again, then turn it back on."
)
NOT_STARTED = "Windows didn't let the installer start. Download it from the release page instead."

Progress = Callable[[int, int], None]  # bytes so far, bytes in all
Cancelled = Callable[[], bool]

log = logging.getLogger(__name__)


class UpdateFailed(Exception):
    """The update couldn't be downloaded, checked or started. The message is for the user."""


def updates_dir() -> Path:
    return local_data_dir() / "updates"


def can_install_here(
    executable: str | None = None, frozen: bool | None = None, platform: str = sys.platform
) -> bool:
    """True for a FairShuffle.exe that the installer put on this PC, on Windows."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if not frozen or platform != "win32":
        return False
    return (Path(executable or sys.executable).parent / UNINSTALLER).is_file()


def download(
    release: Release,
    session: requests.Session | None = None,
    progress: Progress | None = None,
    cancelled: Cancelled | None = None,
    folder: Path | None = None,
) -> Path:
    """Download and check the installer. Returns its path, or raises UpdateFailed."""
    http = session or requests.Session()
    target_dir = folder or updates_dir()
    name = f"FairShuffle-{release.version}-setup.exe"
    expected = _expected_hash(release, http, name)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        _remove_old_files(target_dir)
    except OSError:
        log.warning("Update: the updates folder couldn't be prepared")
        raise UpdateFailed("FairShuffle couldn't save the update on this PC.") from None
    part = target_dir / f"{name}.part"
    final = target_dir / name
    digest = hashlib.sha256()
    done = 0
    try:
        with _get(http, release.installer_url, stream=True) as reply, part.open("wb") as file:
            for chunk in reply.iter_content(CHUNK):
                if cancelled is not None and cancelled():
                    raise UpdateFailed("The update was cancelled.")
                done += len(chunk)
                if done > release.installer_size:
                    log.warning("Update: the download is bigger than the release says")
                    raise UpdateFailed(_CHANGED)
                digest.update(chunk)
                file.write(chunk)
                if progress is not None:
                    progress(done, release.installer_size)
    except requests.RequestException as error:
        log.warning("Update: the download failed (%s)", type(error).__name__)
        _discard(part)
        raise UpdateFailed(
            "The download stopped. Check your internet connection and try again."
        ) from None
    except OSError:
        log.warning("Update: the installer couldn't be written")
        _discard(part)
        raise UpdateFailed("FairShuffle couldn't save the update on this PC.") from None
    except UpdateFailed:
        _discard(part)
        raise
    if done != release.installer_size or digest.hexdigest() != expected:
        log.warning("Update: the installer's size or SHA-256 didn't match the release")
        _discard(part)
        raise UpdateFailed(_CHANGED)
    try:
        part.replace(final)
    except OSError:
        log.warning("Update: the installer couldn't be renamed")
        _discard(part)
        raise UpdateFailed("FairShuffle couldn't save the update on this PC.") from None
    log.info("Update: downloaded and checked FairShuffle %s", release.version)
    return final


def start_installer(installer: Path, popen: Callable[..., object] = subprocess.Popen) -> None:
    """Start the checked installer on its own, so it keeps running after FairShuffle quits."""
    flags = 0
    if sys.platform == "win32":  # pragma: no cover  # these exist only on Windows
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        popen([str(installer), *INSTALLER_ARGS], close_fds=True, creationflags=flags)
    except OSError as error:
        # Smart App Control or antivirus can refuse an unsigned installer here. The Windows error
        # number says which; the message itself can hold the path, so it isn't logged.
        code = getattr(error, "winerror", None)
        log.warning(
            "Update: Windows didn't start the installer (%s, WinError %s)",
            type(error).__name__,
            code,
        )
        if code == APP_CONTROL_BLOCKED:
            raise UpdateFailed(SMART_APP_CONTROL) from None
        raise UpdateFailed(NOT_STARTED) from None


_CHANGED = "The download didn't match the release on GitHub, so FairShuffle didn't install it."


def _expected_hash(release: Release, http: requests.Session, name: str) -> str:
    from_file = None
    if release.checksum_url is not None:
        try:
            with _get(http, release.checksum_url, stream=True) as reply:
                body = reply.raw.read(MAX_CHECKSUM_BYTES + 1, decode_content=True)
            if len(body) <= MAX_CHECKSUM_BYTES:
                from_file = read_checksum_file(body.decode("ascii", errors="replace"), name)
        except requests.RequestException, OSError:
            log.warning("Update: the checksum file couldn't be read")
    digest = release.installer_sha256
    if digest is not None and from_file is not None and digest != from_file:
        log.warning("Update: GitHub's digest and the checksum file disagree")
        raise UpdateFailed(_CHANGED)
    expected = digest or from_file
    if expected is None:
        log.warning("Update: release %s has no checksum", release.version)
        raise UpdateFailed("This release has no checksum, so FairShuffle won't install it.")
    return expected


def _get(http: requests.Session, url: str, stream: bool) -> requests.Response:
    """GET url, following redirects only to GitHub's https download hosts. Raises on any other."""
    for _ in range(MAX_REDIRECTS + 1):
        try:
            parts = urlsplit(url)
            safe = (
                parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS and parts.port is None
            )
        except ValueError:  # a malformed port
            safe = False
        if not safe:
            log.warning("Update: refused a download address off GitHub")
            raise UpdateFailed(_CHANGED)
        try:
            reply = http.get(
                url,
                headers={"User-Agent": HEADERS["User-Agent"]},
                timeout=TIMEOUT,
                stream=stream,
                allow_redirects=False,
                auth=no_auth,
            )
        except ValueError:  # requests reads ahead into a malformed redirect address
            log.warning("Update: refused a malformed redirect")
            raise UpdateFailed(_CHANGED) from None
        if reply.is_redirect:
            location = reply.headers.get("Location", "")
            reply.close()
            url = urljoin(url, location)
            continue
        if reply.status_code != 200:
            reply.close()
            log.warning("Update: the download returned HTTP %d", reply.status_code)
            raise requests.HTTPError(f"HTTP {reply.status_code}")
        return reply
    log.warning("Update: too many redirects")
    raise UpdateFailed(_CHANGED)


def _remove_old_files(folder: Path) -> None:
    """Earlier installers and cut-off downloads: only FairShuffle's own file names."""
    for path in folder.glob("FairShuffle-*-setup.exe*"):
        _discard(path)


def _discard(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Update: an old download couldn't be removed")


RUNNING_MUTEX = "FairShuffle.Running"  # packaging/fairshuffle.iss waits on this name
_mutex_handle: int | None = None


def hold_running_mutex() -> bool:
    """Hold a named Windows mutex while FairShuffle runs, so the installer can wait for it to quit.

    Windows frees it when the process ends, however it ends. False off Windows or on failure.
    """
    global _mutex_handle
    if sys.platform != "win32" or _mutex_handle:
        return bool(_mutex_handle)
    import ctypes  # pragma: no cover  # Windows only

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # pragma: no cover
    kernel32.CreateMutexW.restype = ctypes.c_void_p  # pragma: no cover
    handle = kernel32.CreateMutexW(None, False, RUNNING_MUTEX)  # pragma: no cover
    _mutex_handle = handle or None  # pragma: no cover
    return bool(handle)  # pragma: no cover
