# FairShuffle

[![CI](https://github.com/derekburnz/fairshuffle/actions/workflows/ci.yml/badge.svg)](https://github.com/derekburnz/fairshuffle/actions/workflows/ci.yml)
[![Secret scan](https://github.com/derekburnz/fairshuffle/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/derekburnz/fairshuffle/actions/workflows/secret-scan.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**A true shuffle player for Spotify.**

![FairShuffle's picker shuffling a playlist, with the progress bar and time left, then Open in Spotify](docs/screenshots/demo.gif)

A Windows 11 tray app that gives your Spotify playlists a true Fisher-Yates shuffle, two ways:

- **True Shuffle:** while a playlist plays in the Spotify app, tick True Shuffle in FairShuffle's tray menu. The rest of the playlist carries on in a fair random order in Spotify itself, and the playlist is never changed.
- **Shuffle a playlist:** FairShuffle rewrites a playlist's saved order through the Spotify Web API, so you can play it from track 1 with Spotify's own shuffle turned off, on any device.

## Why

Spotify's shuffle is not a plain random shuffle, and people with large playlists notice the same songs coming up again and again. FairShuffle sidesteps it: every order of the playlist is equally likely. True Shuffle hands that order straight to the Spotify app, and Shuffle a playlist writes it into the playlist itself, so it works on every device you play from.

## Install

You need Windows 10 or 11 (64-bit) and a Spotify account. The Spotify developer app you register in step 3 must belong to a Premium account, and True Shuffle needs Premium for whoever uses it.

1. Download `FairShuffle-<version>-setup.exe` from the [latest release](https://github.com/derekburnz/fairshuffle/releases/latest) and run it. It installs for your Windows account only: no admin rights, a Start menu shortcut (a desktop one if you tick it) and an uninstaller in Settings > Apps.
2. FairShuffle isn't code signed yet, so Windows may show "Windows protected your PC". Pick **More info**, then **Run anyway**. Each download has a `.sha256` checksum file next to it if you want to check it (`Get-FileHash .\FairShuffle-<version>-setup.exe`).
3. FairShuffle starts in the notification area (the hidden icons flyout behind `^` on the taskbar; drag the die icon onto the taskbar to keep it in view) and opens **Set up FairShuffle**. Spotify only answers apps it knows, so you register your own free developer app once, in about five minutes: the window opens the Spotify Developer Dashboard, shows the Redirect URI to copy and takes the Client ID. The [setup guide](docs/spotify-setup.md) walks through every field.
4. Press **Save**. Your browser opens Spotify's sign-in page; approve FairShuffle and close the tab when it says you're done.

![The Set up FairShuffle window: three steps, the Redirect URI with Copy, and a box for the Client ID](docs/screenshots/setup-window.png)

Prefer not to install? The release also has a portable zip: unzip it anywhere you can write to and run `FairShuffle.exe`. To start FairShuffle each time you sign in to Windows, tick it in **Settings**. To remove it, uninstall it from Settings > Apps; see the [privacy note](PRIVACY.md) for the few files it leaves behind and how to remove them.

| The picker during a shuffle | Settings | The tray menu |
|---|---|---|
| ![The picker shuffling Road Trip, 31 of 59 steps, about 10 seconds left](docs/screenshots/picker-progress.png) | ![The Settings window with Theme, Start with Windows, Keep date added and Check for updates automatically](docs/screenshots/settings-window.png) | ![The tray menu: Sign out, Shuffle a playlist, Settings, Check for updates, About and Quit](docs/screenshots/tray-menu.png) |

## Using FairShuffle

### Sign in

Right-click the icon and pick **Sign in to Spotify**. Your browser opens Spotify's sign-in page; approve FairShuffle and close the tab when it says you're done. The menu then reads "Signed in as" with your Spotify name. FairShuffle stays signed in across restarts until you pick **Sign out** or six months pass, after which it asks you to sign in again.

### Shuffle a playlist

1. Left-click the icon, or pick **Shuffle a playlist** in its menu. The picker lists every playlist you own or collaborate on, each with its Spotify cover picture and item count. Playlists you only follow can't be reordered, so they aren't listed.
2. Pick a playlist. Type in the search box to narrow a long list.
3. Choose how to write the new order, with **Keep date added when shuffling** in **Settings**:
   - **Fast (unticked, the default):** rewrites the list in a few seconds. Every song's "date added" becomes now, and local files can't be written back, so FairShuffle asks first if the playlist has any.
   - **Keep date added (slower), ticked:** moves the songs one at a time, so dates and local files stay as they were. About 20 seconds for 60 songs. FairShuffle remembers the choice.
4. Press **Shuffle**. The line under the list shows progress; **Cancel** stops a keep-order shuffle between moves, or a fast one before it starts writing.
5. When it's done, a notice says "Shuffled" with the playlist's name.

Before every shuffle FairShuffle saves the current order to `%APPDATA%\FairShuffle\backups`, and afterwards it reads the playlist back to check every song is still there in the new order.

### Play it

Open the playlist in Spotify (the picker's **Open in Spotify** button opens whichever playlist is selected), **turn Spotify's shuffle off** and start from **track 1**. If the songs still show in the old order, set the playlist's sort to **Custom order**. The new order is saved in the playlist itself, so it plays the same on your phone, your PC and any speaker.

### Undo

Pick the playlist and press **Undo** to put back the order from before its last shuffle. Undo is greyed out for a playlist FairShuffle has no backup of. If songs were added since the shuffle, or the playlist has local files, a fast Undo asks before removing them and offers keep-order mode instead, and if a shuffle stops partway (a lost connection, the PC going to sleep or the playlist being edited somewhere else), FairShuffle stops, checks the playlist and offers Undo straight away. Nothing is ever lost on the way: a partly shuffled playlist still holds every song.

### Play a playlist without opening Spotify

Press the round **Play** button beside a playlist in the picker, or select it and press Enter. The sound comes from the Spotify app, so if Spotify isn't running FairShuffle starts it in the background, with its window kept off the taskbar; that takes a few seconds. If Spotify is already playing on another device, such as your phone, the playlist plays there.

With **True Shuffle** off, the playlist plays from track 1 with Spotify's shuffle off, so a playlist you shuffled plays exactly as written. With it on, the playlist plays in a fresh fair random order from the very first song. To see Spotify's window again, press **Open in Spotify**. Play needs Spotify Premium.

### Now playing

The picker's right side shows what Spotify is playing: the cover, title, artist and time, with **Previous**, **Play** or **Pause** and **Next** buttons and the songs up next. It follows whatever Spotify plays on any of your devices, True Shuffle included. ![The picker with the now playing panel: Midnight Avenue by Nova Reyes, 1:24 of 3:41, and five songs up next](docs/screenshots/now-playing.png)

The **Now playing** button by "Your playlists" hides or shows the panel, and FairShuffle remembers which. The buttons need Spotify Premium, and the panel asks Spotify what is playing only while it is on screen. Click the Spotify logo under it to open the song in Spotify.

### True Shuffle (play in a fair order without changing the playlist)

True Shuffle needs Spotify Premium, because Spotify only lets apps control playback for Premium accounts.

1. **The first time only:** if you signed in with v0.5.0 or older, pick **Allow playback control** in the tray menu and approve FairShuffle in the browser once more. It asks for two more permissions: seeing what is playing and controlling playback.
2. In the Spotify app (on this PC or any device), play one of your playlists as usual. It must be one you made or collaborate on, because Spotify only lets apps read the songs of those.
3. Right-click the FairShuffle icon and tick **True Shuffle**, or turn on the **True Shuffle** switch at the top of the picker. The two are the same switch, and the picker's says **On** or **Off** beside it. The song that is playing carries on untouched, and when it ends the rest of the playlist follows in a fair random order. Spotify's shuffle turns off. A notice says how many songs are in the order.
4. Go back to Spotify and listen. Once the fair order has started, Next and Previous follow it, and it keeps playing with FairShuffle closed to the tray.
5. While True Shuffle is on, start any other playlist of yours in Spotify (or the same one again): FairShuffle notices within a few seconds, lets the song you started play out and then plays that playlist in a fresh fair order. Albums, Liked Songs and podcasts play as usual, and True Shuffle waits for your next playlist.
6. To go back to normal, untick **True Shuffle** (or turn the picker's switch off). Spotify's shuffle goes back to how you had it, and the playlist carries on from the song that is playing.

The order is sent to Spotify as a list of songs to play, so nothing is added to your library and the playlist itself is not changed. Local files can't be played this way, so they are left out, and the notice says how many. A very long playlist plays a fair random pick of 1,000 songs; start the playlist again for a fresh pick. If you press Next before the first song ends, the song that comes on plays out in its place, so a song is never cut off.

### Settings

When you start FairShuffle yourself, from the Start menu, a desktop icon or the installer's last page, it opens the playlist picker as soon as your sign-in is ready; starting it again while it runs brings the picker back. Closing the picker leaves FairShuffle in the tray.

Pick **Settings** in the tray menu. **Theme** makes FairShuffle's windows light, dark or the same as Windows (the default); the sun or moon button at the top of the picker switches between light and dark in one click. **Start FairShuffle when I sign in to Windows** puts FairShuffle quietly in the tray each time you sign in, without opening the picker (off by default; only the built FairShuffle.exe can do this, and Windows' own Settings > Apps > Startup page shows the same switch). **Keep date added when shuffling** picks the slower keep-order mode for **Shuffle**. **Check for updates automatically** (on by default) lets FairShuffle look for a new version when you open it and once a day, and tell you when one is out. Changes apply at once.

### Updates

Pick **Check for updates** in the tray menu, or press it in the picker's button row, at any time. When a newer FairShuffle is out, **Update now** downloads the installer from the GitHub release, checks its SHA-256 checksum, closes FairShuffle, installs the new version over the old one and opens it again; your sign-in and settings stay. FairShuffle also looks by itself each time you open it. While a newer version is out, a banner at the top of the picker says so and the button in the row turns into **Get update**, which opens the same window; when the picker is closed, a check in the background shows a notification you can click instead. A portable zip copy, or a run from source, can't update itself and gets **Open download page** instead. FairShuffle 1.0.1 and older don't have the button, so install the first version that does by hand once.

![The update window: FairShuffle 1.1.0 is available, with What's new, Update now and Close](docs/screenshots/update-window.png)

### If something goes wrong

- **"Not connected to a Spotify app yet"**: no Client ID is saved; pick **Set up FairShuffle** in the tray menu.
- **The sign-in page says the redirect URI is invalid**: the Redirect URI in your Spotify app must be exactly the one the setup window shows, `http://127.0.0.1:8888/callback`.
- **The sign-in page complains about the client**: the Client ID is wrong; enter it again with **Change Spotify app** in Settings.
- **True Shuffle says "Open the Spotify app…"**: Spotify only takes commands for a device that is active, so open Spotify and press play first.
- **True Shuffle says it takes over when you play one of your playlists**: it works on playlists you made or collaborate on, not on albums, Liked Songs, podcasts or other people's playlists. It stays on and takes over at your next playlist.
- **Play says Spotify started but didn't connect**: open Spotify from the taskbar and check that you are signed in there with the same account, then press Play again.
- **True Shuffle says Premium is needed**: playback control is a Premium feature of Spotify's Web API, for every user.
- **Windows blocks FairShuffle**: it isn't code signed yet (D16), so SmartScreen asks first (**More info**, **Run anyway**). Smart App Control can block unsigned apps outright; building it yourself (see [Building FairShuffle.exe](#building-fairshuffleexe)) works then.
- **Anything else**: the log is in `%LOCALAPPDATA%\FairShuffle\logs\fairshuffle.log`. Tokens, codes and your home folder are masked before anything is written there.

[`docs/architecture.md`](docs/architecture.md) describes the parts and the sign-in, shuffle and True Shuffle flows.

## Developer setup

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

From source, a `.env` file with your Spotify Client ID wins over the setup window (which works from source too). [`docs/spotify-setup.md`](docs/spotify-setup.md) walks through registering your own Spotify developer app and filling in `.env`. `.env` is gitignored; never commit it.

To try the shuffle against the real Spotify before the picker has its buttons, `scripts/live_shuffle_test.py` works on one playlist only: the one you own named exactly "Shuffle Test". Make one with about 30 songs, sign in from the tray, then quit FairShuffle so the script has the saved sign-in to itself (it refuses to start while the tray app runs, and it takes at most 100 songs):

```powershell
uv run python scripts/live_shuffle_test.py          # finds the playlist; writes nothing
uv run python scripts/live_shuffle_test.py --run    # 5 fast and 5 keep-order shuffles, then an Undo
```

Each step is read back and checked. Fast mode resets the songs' "date added", which is why it runs on a playlist made for testing.

### Building FairShuffle.exe

PyInstaller (D25) bundles Python, Qt and the app into one folder that runs without Python installed. It builds for the system it runs on, so run it on Windows:

```powershell
uv run --group build python scripts/build_exe.py         # makes dist\FairShuffle\FairShuffle.exe
uv run --group build python scripts/build_exe.py --zip   # also dist\FairShuffle-<version>-windows-x64.zip
uv run --group build python scripts/build_exe.py --installer  # also dist\FairShuffle-<version>-setup.exe
```

The installer (D15 C) needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`) and follows `packaging/fairshuffle.iss`: a per-user install with no admin prompt into `%LOCALAPPDATA%\Programs\FairShuffle`, a Start menu shortcut (and a desktop one if ticked) and an uninstaller in Settings > Apps.

The build reads `packaging/fairshuffle.spec`, takes about a minute and starts from a clean folder each time. The built app asks for the Client ID in its setup window, or reads a `.env` you copy next to `FairShuffle.exe` (P5-4). The folder, the zip and the installer never contain a `.env`: the build stops if it finds one. Keep a portable folder somewhere only you can write to, such as under your user profile, because anyone who can change a `.env` there can point the app at another Spotify app. The .exe isn't code signed yet (D16), so Smart App Control or SmartScreen may block it.

CI builds the same folder, zip and installer on Windows (`.github/workflows/release.yml`) whenever a pull request touches the build, and smoke tests them: the .exe starts, and the installer installs silently for the current user, puts the Start menu shortcut in place and uninstalls cleanly. When a `v*` tag is pushed (Derek's call), it checks the tag points at a commit on main and matches the app version, then publishes the installer, the zip and their SHA-256 checksums: a pre-release for 0.x versions and a full release from 1.0.0, with the notes from `docs/releases/<tag>.md` when there is one, or adds them to a release already written for that tag (never replacing a file already there).

## Releases and privacy

Every version, from the tray icon in v0.1.0 to the installer in v1.0.0, is in the [changelog](CHANGELOG.md), one milestone of the [roadmap](docs/planning/ROADMAP.md) each. FairShuffle talks only to Spotify, keeps your sign-in in Windows Credential Manager and sends nothing anywhere else; the [privacy note](PRIVACY.md) lists exactly what it sends and keeps.

## How this project is run

FairShuffle is a solo portfolio project run like a team project:

- Every change goes through a pull request linked to an issue, with Conventional Commit messages and a squash merge.
- `main` is protected: a pull request merges only when the secret scan, lint and type checks and tests on Windows all pass.
- gitleaks scans for secrets before every commit and again in CI, and Dependabot keeps actions, Python packages and hooks current.
- Every design choice is recorded with its reason in [`docs/planning/DECISIONS.md`](docs/planning/DECISIONS.md).
- [Claude Code](https://claude.com/claude-code) helps build it, with project agents for security review, tests and docs in [`.claude/`](.claude/).

## License

[MIT](LICENSE). The Spotify logo the picker shows beside playlist covers is a trademark of Spotify AB, used as Spotify's [design guidelines](https://developer.spotify.com/documentation/design) ask for its content; it is not covered by the MIT license.
