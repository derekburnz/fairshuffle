# Developing FairShuffle

FairShuffle is Windows-only for now. You need [Git for Windows](https://git-scm.com/download/win), [uv](https://docs.astral.sh/uv/) and [gitleaks](https://github.com/gitleaks/gitleaks), which the pre-commit hook runs before every commit:

```powershell
winget install --id astral-sh.uv -e
winget install --id Gitleaks.Gitleaks -e
```

Then clone the repo and set it up:

```powershell
git clone https://github.com/derekburnz/fairshuffle.git
cd fairshuffle
uv sync                     # installs Python 3.14 if needed, then every dependency from uv.lock
uv run pre-commit install   # runs gitleaks, ruff and hygiene checks before every commit
```

Run the app and the same checks CI runs:

```powershell
uv run python -m fairshuffle             # the icon appears under ^ on the taskbar
uv run python -m fairshuffle --version
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest --cov=fairshuffle
```

If you use Claude Code with this repo, its `pyright-lsp` plugin needs pyright installed for your user, at the version `uv.lock` pins:

```powershell
uv tool install "pyright[nodejs]==1.1.414"
```

From source, a `.env` file with your Spotify Client ID wins over the setup window (which works from source too). [`spotify-setup.md`](spotify-setup.md) walks through registering your own Spotify developer app and filling in `.env`. `.env` is gitignored; never commit it.

To try the shuffle against the real Spotify before the picker has its buttons, `scripts/live_shuffle_test.py` works on one playlist only: the one you own named exactly "Shuffle Test". Make one with about 30 songs, sign in from the tray, then quit FairShuffle so the script has the saved sign-in to itself (it refuses to start while the tray app runs, and it takes at most 100 songs):

```powershell
uv run python scripts/live_shuffle_test.py          # finds the playlist; writes nothing
uv run python scripts/live_shuffle_test.py --run    # 5 fast and 5 keep-order shuffles, then an Undo
```

Each step is read back and checked. Fast mode resets the songs' "date added", which is why it runs on a playlist made for testing.

[`architecture.md`](architecture.md) describes the parts and the sign-in, shuffle and True Shuffle flows.

## Building FairShuffle.exe

PyInstaller (D25) bundles Python, Qt and the app into one folder that runs without Python installed. It builds for the system it runs on, so run it on Windows:

```powershell
uv run --group build python scripts/build_exe.py         # makes dist\FairShuffle\FairShuffle.exe
uv run --group build python scripts/build_exe.py --zip   # also dist\FairShuffle-<version>-windows-x64.zip
uv run --group build python scripts/build_exe.py --installer  # also dist\FairShuffle-<version>-setup.exe
```

The installer (D15 C) needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`) and follows `packaging/fairshuffle.iss`: a per-user install with no admin prompt into `%LOCALAPPDATA%\Programs\FairShuffle`, a Start menu shortcut (and a desktop one if ticked) and an uninstaller in Settings > Apps.

The build reads `packaging/fairshuffle.spec`, takes about a minute and starts from a clean folder each time. The built app asks for the Client ID in its setup window, or reads a `.env` you copy next to `FairShuffle.exe` (P5-4). The folder, the zip and the installer never contain a `.env`: the build stops if it finds one. Keep a portable folder somewhere only you can write to, such as under your user profile, because anyone who can change a `.env` there can point the app at another Spotify app. The .exe isn't code signed yet (D16), so Smart App Control or SmartScreen may block it.

CI builds the same folder, zip and installer on Windows (`.github/workflows/release.yml`) whenever a pull request touches the build, and smoke tests them: the .exe starts, and the installer installs silently for the current user, puts the Start menu shortcut in place and uninstalls cleanly. When a `v*` tag is pushed (Derek's call), it checks the tag points at a commit on main and matches the app version, then publishes the installer, the zip and their SHA-256 checksums: a pre-release for 0.x versions and a full release from 1.0.0, with the notes from `docs/releases/<tag>.md` when there is one, or adds them to a release already written for that tag (never replacing a file already there).

## The demo video and screenshots

`docs/screenshots/demo.gif`, the video at the top of the README, is drawn from the real picker window with made-up playlists and songs, so it can be made again after any change to the window (P8-5). Run both on Windows for the look the app has there:

```powershell
uv run --group docs python scripts/make_demo.py          # the README's demo video
uv run --group docs python scripts/make_screenshots.py   # the pictures in the guides
```

## How this project is run

FairShuffle is a solo portfolio project run like a team project:

- Every change goes through a pull request linked to an issue, with Conventional Commit messages and a squash merge.
- `main` is protected: a pull request merges only when the secret scan, lint and type checks and tests on Windows all pass.
- gitleaks scans for secrets before every commit and again in CI, and Dependabot keeps actions, Python packages and hooks current.
- Every design choice is recorded with its reason in [`docs/planning/DECISIONS.md`](planning/DECISIONS.md).
- [Claude Code](https://claude.com/claude-code) helps build it, with project agents for security review, tests and docs in [`.claude/`](../.claude/).
