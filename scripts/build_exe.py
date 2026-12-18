"""Builds the FairShuffle folder with FairShuffle.exe in it (D25: PyInstaller, one folder).

    uv run --group build python scripts/build_exe.py         # makes dist/FairShuffle/
    uv run --group build python scripts/build_exe.py --zip   # and dist/FairShuffle-<version>-...zip
    uv run --group build python scripts/build_exe.py --installer  # and ...-setup.exe

The installer (D15 C, #163) comes from Inno Setup 6 following packaging/fairshuffle.iss. Install
Inno Setup first (winget install JRSoftware.InnoSetup, or set ISCC to its ISCC.exe); CI's Windows
runners have it.

PyInstaller follows packaging/fairshuffle.spec. It bundles Python, Qt and FairShuffle's code,
so the folder runs on a PC without Python. It builds for the system it runs on, so run it on
Windows; CI does the same for the pre-release (#34).

The folder also gets the license and .env.example. Never your .env: the Client ID stays on your
PC, and the build refuses to finish if a .env ended up in the folder anyway. The .exe is not
code signed yet (D16), so Smart App Control or SmartScreen may block it on a PC that has them on.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "packaging" / "fairshuffle.spec"
ISS = ROOT / "packaging" / "fairshuffle.iss"
DIST = ROOT / "dist"
WORK = ROOT / "build" / "pyinstaller"
NAME = "FairShuffle"
EXTRAS = ("LICENSE", ".env.example")  # copied next to the .exe
ALLOWED_ENV = ".env.example"  # the only .env-like file that ships; it holds placeholders


def forbidden(path: Path) -> str | None:
    """Why path must never ship, or None. A .env (or .env.local, my.env...) holds the developer's
    Client ID; an installed package's direct_url.json holds the project's absolute path, which
    on Windows includes the user name."""
    name = path.name.lower()  # Windows file names ignore case: .ENV is .env
    if name != ALLOWED_ENV and (name.startswith(".env") or name.endswith(".env")):
        return "A .env file is in the build folder. Remove it; it must never ship."
    if name == "direct_url.json":
        return "Package metadata with a local path is in the build folder; it must never ship."
    return None


class BuildError(Exception):
    """The build didn't produce a usable folder. The message says why."""


def version() -> str:
    sys.path.insert(0, str(ROOT / "src"))
    from fairshuffle import __version__

    return __version__


def zip_name(app_version: str) -> str:
    return f"{NAME}-{app_version}-windows-x64"


def run_pyinstaller() -> None:
    """Run PyInstaller in its own process, as its docs recommend, so nothing leaks between runs."""
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC),
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST),
        "--workpath",
        str(WORK),
    ]
    if subprocess.run(command, cwd=ROOT, check=False).returncode != 0:  # noqa: S603  # fixed args
        raise BuildError("PyInstaller failed; its output above says why.")


def finish_folder(folder: Path) -> None:
    """Add the extras, then check the folder has the app and nothing it must not have."""
    exe = folder / (f"{NAME}.exe" if sys.platform == "win32" else NAME)
    if not exe.is_file():
        raise BuildError(f"PyInstaller finished but {exe.name} is missing.")
    for extra in EXTRAS:
        shutil.copy2(ROOT / extra, folder / extra)
    for path in folder.rglob("*"):
        reason = forbidden(path)
        if reason is not None:
            raise BuildError(reason)


def make_zip(folder: Path, app_version: str) -> Path:
    """Zip the folder so it unpacks as one FairShuffle folder."""
    archive = shutil.make_archive(
        str(folder.parent / zip_name(app_version)), "zip", folder.parent, folder.name
    )
    return Path(archive)


def installer_name(app_version: str) -> str:
    return f"{NAME}-{app_version}-setup.exe"


def find_iscc() -> Path:
    """Inno Setup's compiler: the ISCC environment variable, then PATH, then where Inno Setup 6
    installs for all users or for one user."""
    candidates: list[str | None] = [os.environ.get("ISCC"), shutil.which("iscc")]
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        folder = os.environ.get(base)
        if folder:
            sub = "Programs/Inno Setup 6" if base == "LOCALAPPDATA" else "Inno Setup 6"
            candidates.append(str(Path(folder) / sub / "ISCC.exe"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise BuildError("Inno Setup 6 isn't installed. Run: winget install JRSoftware.InnoSetup")


def iscc_command(iscc: Path, folder: Path, app_version: str) -> list[str]:
    return [
        str(iscc),
        "/Q",  # quiet: only errors and warnings
        f"/DAppVersion={app_version}",
        f"/DSourceDir={folder}",
        f"/DOutputDir={DIST}",
        str(ISS),
    ]


def run_iscc(command: Sequence[str]) -> None:
    if subprocess.run(command, cwd=ROOT, check=False).returncode != 0:  # noqa: S603  # fixed args
        raise BuildError("Inno Setup failed; its output above says why.")


def make_installer(
    folder: Path, app_version: str, compile_setup: Callable[[Sequence[str]], None] = run_iscc
) -> Path:
    """Wrap the folder in a per-user installer with a Start menu shortcut."""
    compile_setup(iscc_command(find_iscc(), folder, app_version))
    setup = DIST / installer_name(app_version)
    if not setup.is_file():
        raise BuildError(f"Inno Setup finished but {setup.name} is missing.")
    return setup


def main(
    argv: Sequence[str] | None = None,
    build: Callable[[], None] = run_pyinstaller,
    compile_setup: Callable[[Sequence[str]], None] = run_iscc,
) -> int:
    parser = argparse.ArgumentParser(description="Build the FairShuffle folder with PyInstaller.")
    parser.add_argument("--zip", action="store_true", help="also zip the folder for a release")
    parser.add_argument(
        "--installer", action="store_true", help="also make the installer with Inno Setup"
    )
    args = parser.parse_args(argv)
    app_version = version()
    folder = DIST / NAME
    try:
        build()
        finish_folder(folder)
        archive = make_zip(folder, app_version) if args.zip else None
        setup = make_installer(folder, app_version, compile_setup) if args.installer else None
    except BuildError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    # Paths relative to the project folder, so the output never shows the Windows user name.
    print(f"Built FairShuffle {app_version} in {DIST.name}/{NAME}")
    if archive is not None:
        print(f"Zipped it as {DIST.name}/{archive.name}")
    if setup is not None:
        print(f"Made the installer {DIST.name}/{setup.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
