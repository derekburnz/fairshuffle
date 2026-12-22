"""Downloading, checking and starting an update (V1-4). No real network and nothing is run."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import requests
import responses

from fairshuffle.update.installer import (
    INSTALLER_ARGS,
    UpdateFailed,
    can_install_here,
    download,
    start_installer,
)
from fairshuffle.update.release import Release

BASE = "https://github.com/derekburnz/fairshuffle/releases/download/v1.2.0"
NAME = "FairShuffle-1.2.0-setup.exe"
BODY = b"fake installer bytes for tests" * 100
GOOD = hashlib.sha256(BODY).hexdigest()
ASSET_HOST = "https://objects.githubusercontent.com/github-production-release-asset/1/abc"


def make_release(sha: str | None = GOOD, checksum: bool = True, size: int = len(BODY)) -> Release:
    return Release(
        version="1.2.0",
        page_url="https://github.com/derekburnz/fairshuffle/releases/tag/v1.2.0",
        installer_url=f"{BASE}/{NAME}",
        installer_size=size,
        installer_sha256=sha,
        checksum_url=f"{BASE}/{NAME}.sha256" if checksum else None,
    )


def serve(installer: bytes = BODY, checksum: str | None = f"{GOOD}  {NAME}") -> None:
    responses.get(f"{BASE}/{NAME}", status=302, headers={"Location": ASSET_HOST})
    responses.get(ASSET_HOST, body=installer)
    if checksum is not None:
        responses.get(f"{BASE}/{NAME}.sha256", body=checksum)


@responses.activate
def test_a_good_download_is_saved_after_its_check(tmp_path: Path) -> None:
    serve()
    seen: list[tuple[int, int]] = []

    path = download(
        make_release(),
        requests.Session(),
        progress=lambda d, t: seen.append((d, t)),
        folder=tmp_path,
    )

    assert path == tmp_path / NAME
    assert path.read_bytes() == BODY
    assert seen[-1] == (len(BODY), len(BODY))
    assert not (tmp_path / f"{NAME}.part").exists()
    assert all("Authorization" not in c.request.headers for c in responses.calls)


@responses.activate
def test_the_checksum_file_is_enough_without_a_digest(tmp_path: Path) -> None:
    serve()
    assert download(make_release(sha=None), requests.Session(), folder=tmp_path).is_file()


@responses.activate
def test_no_checksum_at_all_means_no_install(tmp_path: Path) -> None:
    serve(checksum=None)
    with pytest.raises(UpdateFailed, match="no checksum"):
        download(make_release(sha=None, checksum=False), requests.Session(), folder=tmp_path)


@responses.activate
def test_digest_and_checksum_file_must_agree(tmp_path: Path) -> None:
    serve(checksum=f"{'0' * 64}  {NAME}")
    with pytest.raises(UpdateFailed, match="didn't match"):
        download(make_release(), requests.Session(), folder=tmp_path)


@responses.activate
def test_an_altered_installer_is_thrown_away(tmp_path: Path) -> None:
    serve(installer=BODY[:-1] + b"X")
    with pytest.raises(UpdateFailed, match="didn't match"):
        download(make_release(), requests.Session(), folder=tmp_path)
    assert list(tmp_path.iterdir()) == []


@responses.activate
def test_a_download_bigger_than_the_release_stops(tmp_path: Path) -> None:
    serve(installer=BODY + b"more")
    with pytest.raises(UpdateFailed, match="didn't match"):
        download(make_release(), requests.Session(), folder=tmp_path)
    assert list(tmp_path.iterdir()) == []


@responses.activate
def test_a_redirect_off_github_is_refused(tmp_path: Path) -> None:
    responses.get(f"{BASE}/{NAME}.sha256", body=f"{GOOD}  {NAME}")
    responses.get(
        f"{BASE}/{NAME}", status=302, headers={"Location": "http://objects.githubusercontent.com/x"}
    )
    with pytest.raises(UpdateFailed):
        download(make_release(), requests.Session(), folder=tmp_path)


@responses.activate
def test_a_redirect_loop_is_refused(tmp_path: Path) -> None:
    responses.get(f"{BASE}/{NAME}.sha256", body=f"{GOOD}  {NAME}")
    responses.get(f"{BASE}/{NAME}", status=302, headers={"Location": f"{BASE}/{NAME}"})
    with pytest.raises(UpdateFailed):
        download(make_release(), requests.Session(), folder=tmp_path)


@responses.activate
def test_a_failed_download_says_so(tmp_path: Path) -> None:
    responses.get(f"{BASE}/{NAME}.sha256", body=f"{GOOD}  {NAME}")
    responses.get(f"{BASE}/{NAME}", status=404)
    with pytest.raises(UpdateFailed, match="download stopped"):
        download(make_release(), requests.Session(), folder=tmp_path)


@responses.activate
def test_cancel_stops_the_download(tmp_path: Path) -> None:
    serve()
    with pytest.raises(UpdateFailed, match="cancelled"):
        download(make_release(), requests.Session(), cancelled=lambda: True, folder=tmp_path)
    assert list(tmp_path.iterdir()) == []


@responses.activate
def test_old_downloads_are_cleared_but_nothing_else(tmp_path: Path) -> None:
    serve()
    (tmp_path / "FairShuffle-1.1.0-setup.exe").write_bytes(b"old")
    (tmp_path / "FairShuffle-1.1.0-setup.exe.part").write_bytes(b"old")
    (tmp_path / "keep.txt").write_text("mine")

    download(make_release(), requests.Session(), folder=tmp_path)

    assert sorted(p.name for p in tmp_path.iterdir()) == [NAME, "keep.txt"]


def test_only_an_installed_exe_on_windows_updates_itself(tmp_path: Path) -> None:
    exe = tmp_path / "FairShuffle.exe"
    exe.write_bytes(b"")
    assert not can_install_here(str(exe), frozen=True, platform="win32")  # portable zip copy
    (tmp_path / "unins000.exe").write_bytes(b"")
    assert can_install_here(str(exe), frozen=True, platform="win32")
    assert not can_install_here(str(exe), frozen=False, platform="win32")  # from source
    assert not can_install_here(str(exe), frozen=True, platform="linux")


def test_the_installer_starts_silently_and_relaunches(tmp_path: Path) -> None:
    calls: list[tuple[Any, ...]] = []

    def fake_popen(args: list[str], **kwargs: Any) -> None:
        calls.append((args, kwargs))

    start_installer(tmp_path / NAME, popen=fake_popen)

    args, kwargs = calls[0]
    assert args == [str(tmp_path / NAME), *INSTALLER_ARGS]
    assert "/SILENT" in args and "/RELAUNCH=1" in args
    assert kwargs["close_fds"] is True


def test_smart_app_control_is_named(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    def blocked(*_args: Any, **_kwargs: Any) -> None:
        error = OSError(f"{tmp_path} An Application Control policy has blocked this file")
        error.winerror = 4551  # type: ignore[attr-defined]  # set by Windows on a real block
        raise error

    with pytest.raises(UpdateFailed, match="Smart App Control"):
        start_installer(tmp_path / NAME, popen=blocked)
    assert "WinError 4551" in caplog.text
    assert str(tmp_path) not in caplog.text


def test_a_blocked_installer_becomes_a_message(tmp_path: Path) -> None:
    def blocked(*_args: Any, **_kwargs: Any) -> None:
        raise PermissionError("An Application Control policy has blocked this file")

    with pytest.raises(UpdateFailed, match="release page"):
        start_installer(tmp_path / NAME, popen=blocked)


@responses.activate
def test_a_redirect_with_a_broken_port_is_refused(tmp_path: Path) -> None:
    responses.get(f"{BASE}/{NAME}.sha256", body=f"{GOOD}  {NAME}")
    responses.get(
        f"{BASE}/{NAME}",
        status=302,
        headers={"Location": "https://objects.githubusercontent.com:99999/x"},
    )
    with pytest.raises(UpdateFailed, match="didn't match"):
        download(make_release(), requests.Session(), folder=tmp_path)


@responses.activate
def test_no_netrc_login_is_ever_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("machine github.com login fake-user password fake-password\n")
    monkeypatch.setenv("NETRC", str(netrc))
    serve()

    download(make_release(), requests.Session(), folder=tmp_path / "dl")

    assert all("Authorization" not in c.request.headers for c in responses.calls)
