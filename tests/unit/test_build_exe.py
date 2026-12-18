"""The build script around PyInstaller (D25): what it adds, refuses and zips.

PyInstaller itself is not run here (a minute or more, and the CI build job covers it, #34). The
tests point the script at a temp folder and stand in for PyInstaller with a fake build.
"""

from __future__ import annotations

import importlib.util
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_exe.py"


@pytest.fixture
def build_exe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("build_exe", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "DIST", tmp_path / "dist")
    yield module


def fake_build(module: ModuleType, extra: str | None = None) -> None:
    """What PyInstaller leaves: the app folder with the .exe and its _internal folder."""
    folder = module.DIST / module.NAME
    (folder / "_internal").mkdir(parents=True)
    exe = "FairShuffle.exe" if sys.platform == "win32" else "FairShuffle"
    (folder / exe).write_bytes(b"MZ fake exe")
    if extra is not None:
        (folder / extra).parent.mkdir(parents=True, exist_ok=True)
        (folder / extra).write_text("SPOTIFY_CLIENT_ID=fake-client-id-for-tests\n")


def test_the_folder_gets_the_license_and_env_example(build_exe: ModuleType) -> None:
    assert build_exe.main([], build=lambda: fake_build(build_exe)) == 0

    folder = build_exe.DIST / "FairShuffle"
    assert (folder / "LICENSE").read_text().startswith("MIT License")
    assert "your-client-id-here" in (folder / ".env.example").read_text()


def test_zip_unpacks_as_one_fairshuffle_folder(build_exe: ModuleType) -> None:
    assert build_exe.main(["--zip"], build=lambda: fake_build(build_exe)) == 0

    archive = build_exe.DIST / f"FairShuffle-{build_exe.version()}-windows-x64.zip"
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
    assert all(name.startswith("FairShuffle/") for name in names)
    assert "FairShuffle/LICENSE" in names
    assert not any(name.endswith("/.env") for name in names)


@pytest.mark.parametrize(
    "where",
    [
        ".env",
        "_internal/.env",
        ".env.local",
        ".env.bak",
        "my.env",
        "_internal/x/.env",
        ".ENV",
        "My.Env",
    ],
)
def test_a_env_file_in_the_folder_stops_the_build(
    build_exe: ModuleType, where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert build_exe.main(["--zip"], build=lambda: fake_build(build_exe, where)) == 1

    assert "must never ship" in capsys.readouterr().err
    assert not list(build_exe.DIST.glob("*.zip"))


def test_a_missing_exe_stops_the_build(
    build_exe: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert build_exe.main([], build=lambda: None) == 1

    assert "is missing" in capsys.readouterr().err


def test_a_failed_pyinstaller_run_stops_the_build(
    build_exe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Failed:
        returncode = 1

    commands: list[list[str]] = []
    monkeypatch.setattr(
        build_exe.subprocess, "run", lambda command, **_: commands.append(command) or Failed()
    )

    assert build_exe.main([]) == 1
    assert commands[0][1:4] == ["-m", "PyInstaller", str(build_exe.SPEC)]
    assert "--noconfirm" in commands[0] and "--clean" in commands[0]
    assert "PyInstaller failed" in capsys.readouterr().err


def test_the_spec_builds_one_windowed_folder_without_upx() -> None:
    spec = (SCRIPT.parents[1] / "packaging" / "fairshuffle.spec").read_text()

    assert "console=False" in spec
    assert spec.count("upx=False") == 2  # on the EXE and on the COLLECT
    assert "COLLECT(" in spec  # one folder, not one file


def test_package_metadata_with_a_local_path_stops_the_build(
    build_exe: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    def build() -> None:
        fake_build(build_exe)
        info = build_exe.DIST / "FairShuffle" / "_internal" / "fairshuffle-0.4.0.dist-info"
        info.mkdir()
        (info / "direct_url.json").write_text('{"url": "file:///C:/Users/someone/project"}')

    assert build_exe.main([], build=build) == 1

    assert "local path" in capsys.readouterr().err


def fake_iscc(
    module: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], Callable[[list[str]], None]]:
    """Stands in for Inno Setup: records the command and leaves the setup .exe where ISCC would."""
    iscc = tmp_path / "Inno Setup 6" / "ISCC.exe"
    iscc.parent.mkdir()
    iscc.write_bytes(b"MZ fake iscc")
    monkeypatch.setenv("ISCC", str(iscc))
    calls: list[str] = []

    def compile_setup(command: list[str]) -> None:
        calls.extend(command)
        (module.DIST / module.installer_name(module.version())).write_bytes(b"MZ fake setup")

    return calls, compile_setup


def test_the_installer_is_built_from_the_folder_with_the_version(
    build_exe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls, compile_setup = fake_iscc(build_exe, tmp_path, monkeypatch)

    code = build_exe.main(
        ["--installer"], build=lambda: fake_build(build_exe), compile_setup=compile_setup
    )

    assert code == 0
    version = build_exe.version()
    assert calls[0].endswith("ISCC.exe")
    assert f"/DAppVersion={version}" in calls
    assert f"/DSourceDir={build_exe.DIST / 'FairShuffle'}" in calls
    assert calls[-1].endswith("fairshuffle.iss")
    assert (build_exe.DIST / f"FairShuffle-{version}-setup.exe").is_file()


def test_no_inno_setup_stops_the_build_and_says_how_to_get_it(
    build_exe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("ISCC", "ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(build_exe.shutil, "which", lambda _name: None)

    code = build_exe.main(["--installer"], build=lambda: fake_build(build_exe))

    assert code == 1
    assert "winget install JRSoftware.InnoSetup" in capsys.readouterr().err


def test_an_installer_that_isnt_written_stops_the_build(
    build_exe: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_iscc(build_exe, tmp_path, monkeypatch)

    code = build_exe.main(
        ["--installer"], build=lambda: fake_build(build_exe), compile_setup=lambda _command: None
    )

    assert code == 1


def test_the_installer_script_is_per_user_with_a_start_menu_shortcut() -> None:
    script = (SCRIPT.parents[1] / "packaging" / "fairshuffle.iss").read_text(encoding="utf-8")

    assert "PrivilegesRequired=lowest" in script  # no admin rights, no UAC prompt
    assert '{autoprograms}\\{#AppName}"; Filename: "{app}\\{#AppExe}"' in script
    assert 'Excludes: ".env*"' in script  # nothing of a developer's ever ships
    assert "Flags: uninsdeletevalue" in script  # the start with Windows entry goes on uninstall
    assert "AppId={{FE332745-E201-4D8C-BD8D-A69DA432B81C}" in script  # never changes
