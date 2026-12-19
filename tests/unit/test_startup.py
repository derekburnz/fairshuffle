"""Start with Windows (#173): the Run key entry, through a fake registry."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest
from fakes.fake_registry import FakeRegistry

from fairshuffle.storage import startup
from fairshuffle.storage.startup import StartWithWindows, command_for

EXE = Path("C:/Program Files/FairShuffle/FairShuffle.exe")


def test_it_is_off_by_default() -> None:
    assert not StartWithWindows(EXE, FakeRegistry()).is_on()


def test_turning_it_on_writes_the_quoted_exe_path_and_off_removes_it() -> None:
    registry = FakeRegistry()
    start = StartWithWindows(EXE, registry)

    assert start.set_on(True)
    assert registry.value == f'"{EXE}"' == command_for(EXE)
    assert start.is_on()

    assert start.set_on(False)
    assert registry.value is None
    assert not start.is_on()


def test_an_entry_for_another_copy_counts_as_off() -> None:
    registry = FakeRegistry('"D:/old/FairShuffle/FairShuffle.exe"')
    start = StartWithWindows(EXE, registry)

    assert not start.is_on()
    start.set_on(True)
    assert registry.value == command_for(EXE)  # now points at this copy


def test_switched_off_on_windows_startup_page_counts_as_off() -> None:
    """Windows keeps the Run value and sets its own flag; the box must follow that flag."""
    registry = FakeRegistry(command_for(EXE), switched_off=True)
    start = StartWithWindows(EXE, registry)

    assert not start.is_on()
    assert start.set_on(True)
    assert not registry.off_in_windows  # turning it on here switches it back on there
    assert start.is_on()


@pytest.mark.parametrize(
    ("flag", "off"),
    [
        (None, False),
        (b"", False),
        (bytes([2]) + bytes(11), False),
        (bytes([6]) + bytes(11), False),
        (bytes([3]) + bytes(11), True),
        (bytes([7]) + bytes(11), True),
    ],
)
def test_the_startup_flag_is_read_from_its_first_byte(flag: bytes | None, off: bool) -> None:
    assert startup.is_switched_off(flag) is off


def test_the_path_compares_without_letter_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(startup.os.path, "normcase", str.lower)  # as on Windows
    registry = FakeRegistry(command_for(Path("c:/program files/fairshuffle/fairshuffle.exe")))

    assert StartWithWindows(EXE, registry).is_on()


def test_a_refused_change_says_so_and_logs_no_path(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    start = StartWithWindows(EXE, FakeRegistry(refuse=True))

    assert not start.set_on(True)
    assert "PermissionError" in caplog.text
    assert "Program Files" not in caplog.text


def test_from_source_it_is_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    registry = FakeRegistry()
    start = StartWithWindows(registry=registry)

    assert not start.available
    assert not start.set_on(True)
    assert registry.value is None


def test_the_built_exe_is_found_when_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(EXE))

    expected = EXE if sys.platform == "win32" else None
    assert startup.built_exe() == expected


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry")
def test_the_real_registry_can_be_read() -> None:
    registry = startup.WindowsRegistry()
    value = registry.read()  # read only: tests never write the registry

    assert value is None or isinstance(value, str)
    assert isinstance(registry.switched_off(), bool)
