"""The update check (V1-4): GitHub's newest release, read as untrusted data. No real network."""

from __future__ import annotations

from typing import Any

import pytest
import requests
import responses

from fairshuffle.update.release import (
    LATEST_URL,
    CheckResult,
    Release,
    UpdateCheckFailed,
    check,
    parse_version,
    read_checksum_file,
    read_release,
)

HASH = "ab" * 32
BASE = "https://github.com/derekburnz/fairshuffle/releases/download"


def release_json(tag: str = "v1.2.0", **changes: Any) -> dict[str, Any]:
    version = tag[1:]
    name = f"FairShuffle-{version}-setup.exe"
    data: dict[str, Any] = {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": name,
                "size": 1234,
                "digest": f"sha256:{HASH}",
                "browser_download_url": f"{BASE}/{tag}/{name}",
            },
            {
                "name": f"{name}.sha256",
                "size": 93,
                "digest": None,
                "browser_download_url": f"{BASE}/{tag}/{name}.sha256",
            },
            {
                "name": f"FairShuffle-{version}-windows-x64.zip",
                "size": 99,
                "browser_download_url": f"{BASE}/{tag}/FairShuffle-{version}-windows-x64.zip",
            },
        ],
    }
    data.update(changes)
    return data


def test_versions_compare_as_numbers() -> None:
    assert parse_version("1.10.0") > parse_version("1.9.9")
    assert parse_version("v2.0.0") == (2, 0, 0)
    for bad in ("1.0", "1.0.0-beta", "v1.0.0.1", "", "x1.0.0"):
        with pytest.raises(ValueError):
            parse_version(bad)


def test_a_full_release_is_read() -> None:
    release = read_release(release_json())

    assert release == Release(
        version="1.2.0",
        page_url="https://github.com/derekburnz/fairshuffle/releases/tag/v1.2.0",
        installer_url=f"{BASE}/v1.2.0/FairShuffle-1.2.0-setup.exe",
        installer_size=1234,
        installer_sha256=HASH,
        checksum_url=f"{BASE}/v1.2.0/FairShuffle-1.2.0-setup.exe.sha256",
    )


def test_newer_only_when_the_release_is_ahead() -> None:
    release = read_release(release_json())
    assert CheckResult("1.0.1", release).newer
    assert not CheckResult("1.2.0", release).newer
    assert not CheckResult("1.3.0", release).newer
    assert not CheckResult("1.0.1", None).newer


@pytest.mark.parametrize(
    "data",
    [
        [],
        release_json(draft=True),
        release_json(prerelease=True),
        release_json(tag_name="v1.2.0-rc1"),
        release_json(tag_name="1.2.0"),
        release_json(assets="nope"),
        release_json(assets=[]),
    ],
)
def test_releases_it_cannot_install_are_ignored(data: Any) -> None:
    assert read_release(data) is None


def test_an_installer_address_off_this_repo_is_refused() -> None:
    data = release_json()
    data["assets"][0]["browser_download_url"] = "https://evil.example/FairShuffle-1.2.0-setup.exe"
    assert read_release(data) is None
    data["assets"][0]["browser_download_url"] = f"{BASE}/v1.1.0/FairShuffle-1.2.0-setup.exe"
    assert read_release(data) is None


@pytest.mark.parametrize("size", [0, -1, "1234", 10**10])
def test_an_odd_installer_size_is_refused(size: Any) -> None:
    data = release_json()
    data["assets"][0]["size"] = size
    assert read_release(data) is None


def test_two_installers_with_the_same_name_are_refused() -> None:
    data = release_json()
    data["assets"].append(dict(data["assets"][0]))
    assert read_release(data) is None


@pytest.mark.parametrize("digest", [None, "md5:abc", "sha256:xyz", f"sha256:{HASH}00"])
def test_a_missing_or_odd_digest_leaves_the_checksum_file(digest: Any) -> None:
    data = release_json()
    data["assets"][0]["digest"] = digest
    release = read_release(data)
    assert release is not None
    assert release.installer_sha256 is None
    assert release.checksum_url is not None


def test_checksum_files_are_read_strictly() -> None:
    name = "FairShuffle-1.2.0-setup.exe"
    assert read_checksum_file(f"{HASH.upper()}  {name}\n", name) == HASH
    assert read_checksum_file(f"{HASH}  other.exe", name) is None
    assert read_checksum_file(f"{HASH}", name) is None
    assert read_checksum_file(f"nothex  {name}", name) is None


@responses.activate
def test_check_asks_github_without_any_token() -> None:
    responses.get(LATEST_URL, json=release_json())

    result = check(requests.Session(), current="1.0.1")

    assert result.newer
    sent = responses.calls[0].request
    assert "Authorization" not in sent.headers
    assert str(sent.headers["User-Agent"]).startswith("FairShuffle/")
    assert sent.headers["Accept"] == "application/vnd.github+json"


@responses.activate
def test_no_release_yet_is_not_an_error() -> None:
    responses.get(LATEST_URL, status=404)
    assert check(requests.Session(), current="1.0.1") == CheckResult("1.0.1", None)


@responses.activate
@pytest.mark.parametrize(
    ("status", "words"), [(403, "busy"), (429, "busy"), (500, "unexpected"), (302, "unexpected")]
)
def test_github_errors_become_a_message(status: int, words: str) -> None:
    responses.get(LATEST_URL, status=status, headers={"Location": "https://evil.example/"})
    with pytest.raises(UpdateCheckFailed, match=words):
        check(requests.Session())


@responses.activate
def test_a_reply_that_isnt_json_becomes_a_message() -> None:
    responses.get(LATEST_URL, body="<html>")
    with pytest.raises(UpdateCheckFailed, match="unexpected"):
        check(requests.Session())


@responses.activate
def test_no_connection_becomes_a_message() -> None:
    responses.get(LATEST_URL, body=requests.ConnectionError("down"))
    with pytest.raises(UpdateCheckFailed, match="internet connection"):
        check(requests.Session())
