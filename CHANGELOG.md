# Changelog

Every release of FairShuffle, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/). Each version is one milestone of the [roadmap](docs/planning/ROADMAP.md); the reasons behind each choice are in [`docs/planning/DECISIONS.md`](docs/planning/DECISIONS.md).

## [Unreleased]

### Fixed

- When Windows' Smart App Control blocks the installer, the update window now says so and how to update, instead of pointing at the release page, whose download is blocked too. The log records the Windows error number (V1-27, #257).

## [1.4.0] - 2026-12-22

A volume slider in the now playing panel.

### Added

- A volume slider in the now playing panel, under **Previous**, **Play** or **Pause** and **Next**. It sets Spotify's volume on the device that is playing, not the Windows volume, and a click on its track goes straight to that volume. The speaker beside it is crossed out at 0. Some devices, such as phones, keep their own volume: the slider is greyed for those. Needs Spotify Premium, like the buttons (V1-25).

## [1.3.1] - 2026-12-22

True Shuffle's Up next turns fair the moment it goes on, a much shorter README with a one-click download, and a new demo video.

### Added

- Every release now also carries the installer as `FairShuffle-Setup.exe`, a name without the version, so one link always gets the newest one (#241).

### Changed

- The README is much shorter: a download button, connecting to Spotify and the two ways to shuffle. The full instructions moved to [How to use FairShuffle](docs/how-to-use.md) and the developer part to [Developing FairShuffle](docs/development.md) (#241).
- True Shuffle turns Spotify's Up next fair the moment it goes on, and the song playing keeps playing untouched. FairShuffle keeps the next 10 songs of the fair order in Spotify's queue and adds the next one as each song comes on, so Next follows the fair order straight away and every song you hear is fair. Before, the fair order only took over when the song playing ended. If Spotify won't take a song for its queue, the rest of the order takes over when the queued songs have played, as before (V1-23).
- The demo video now shows True Shuffle first, with the songs up next turning random as it goes on, and Shuffle a playlist at the end (#241).

## [1.3.0] - 2026-12-22

A Play button on every playlist, light and dark mode, and an update that announces itself when you open FairShuffle.

### Added

- A round **Play** button on every playlist in the picker plays it in Spotify, so you no longer have to open Spotify and press play there. If Spotify isn't running, FairShuffle starts it in the background with its window off the taskbar. With True Shuffle on, a fair random order plays from the very first song; with it off, the playlist plays from track 1 with Spotify's shuffle off. Enter in the list does the same for the selected playlist. Needs Spotify Premium (V1-19).
- A button at the top of the picker, beside **Now playing**, switches FairShuffle between light and dark mode: a sun in dark mode, a moon in light mode. **Theme** in Settings has the same choice plus **Same as Windows**, which stays the default. FairShuffle remembers it, and the tray icon keeps matching the taskbar (V1-18).

### Fixed

- When Windows went from light to dark or back while the picker was open, the True Shuffle card and the songs up next kept the old colours and could become unreadable (V1-18).
- In light mode the selected playlist's name, item count and Play button were white on almost white. They now keep the normal text colour (#239).

### Changed

- FairShuffle looks for a newer version every time you open it, not only once a day, and while one is out a banner at the top of the picker says so. Before, an update published after that day's check stayed unseen until the next one, and then showed only as a brief notification. The Settings box is now called **Check for updates automatically** (V1-15).
- **Check for updates** in the picker is now a button in the row with **Open in Spotify**, **Undo** and **Shuffle**, and turns into **Get update** while a newer version is out. **Cancel** takes its place while a shuffle runs (V1-16).
- The now playing panel's **Previous**, **Play** or **Pause** and **Next** buttons are white circles with an outline and dark symbols, in light and dark mode alike. Before, they took their look from Windows and came out dark on dark in dark mode, which made them hard to find (V1-17).

## [1.2.0] - 2026-12-20

A now playing panel in the picker, Check for updates beside the version number, and the picker opening when you start FairShuffle. The first release that 1.1.0 can install from inside the app (V1-14).

### Added

- A **Now playing** panel on the right of the picker shows the song playing in Spotify with its cover, title, artist and time, Previous, Play or Pause and Next buttons, and the songs up next. The **Now playing** button by "Your playlists" hides or shows it, and FairShuffle remembers which. It reads Spotify only while it is on screen, and the buttons need Spotify Premium (V1-10).
- The foot of the picker shows FairShuffle's version and a **Check for updates** link, the same as the tray menu item (V1-13).

### Changed

- Starting FairShuffle yourself (Start menu, desktop icon, the installer's last page, or opening it again while it runs) opens the playlist picker once you are signed in, instead of only adding the tray icon. When Windows starts it at sign-in it still stays quietly in the tray: the start with Windows entry now passes `--background`, and an entry saved by 1.1 or older gains it the next time FairShuffle starts (V1-9).
- **Open in Spotify** in the picker works for any selected playlist, not only one just shuffled (V1-8).

## [1.1.0] - 2026-12-20

Playlist covers and a cleaner picker, a True Shuffle that no longer jumps, and updates from inside the app. Published as a pre-release for testing; 1.0.1 stays the latest full release until it passes (V1-8).

### Added

- Each playlist in the picker shows its Spotify cover picture, so you can find it at a glance. Covers download only for the rows on screen, and the Spotify logo beside the list opens the selected playlist in Spotify (V1-2).
- A True Shuffle switch at the top of the picker. It is the same switch as the tray menu's True Shuffle and says On or Off beside it (V1-3).
- **Check for updates** in the tray menu asks GitHub for the newest FairShuffle. **Update now** downloads the installer, checks its size and SHA-256 checksum, closes FairShuffle, installs the update and opens the new version. FairShuffle also checks quietly once a day and shows a notification when an update is out; **Check for updates once a day** in Settings turns that off (V1-4).

### Changed

- Tray menu items and the Settings window's "Change Spotify app" button no longer end in three dots (V1-1).
- A cleaner picker: two-line rows with the item count under the name, "Your playlists" as the heading and Shuffle as the accent-coloured main button. "Signed in as" now shows only in the tray menu and Keep date added only in Settings (V1-3).
- True Shuffle lets the song playing when you tick it play out, then the fair order takes over at the end of the song. Before, the song jumped back to the start for a moment and then forward again, because Spotify starts a song list at 0 s (V1-5).
- While True Shuffle is on, any of your playlists you start in Spotify gets a fair order of its own; before, it only worked on the playlist playing when you ticked it, and the tick cleared itself when you moved on. Albums, podcasts and other people's playlists leave it on and waiting (V1-6).

## [1.0.1] - 2026-12-19

Fixes from the full code review before release testing.

### Fixed

- Saving a new Client ID in the setup window while a browser sign-in is waiting now starts a new sign-in with the new ID; before, the old attempt kept waiting (#191).
- When Spotify ends your sign-in while FairShuffle runs (after six months, or when access is removed), the menu now says so and offers "Sign in again" instead of still showing "Signed in as" (#191).
- A Spotify app that was deleted or a Client ID Spotify no longer knows now opens setup instead of an endless "Try again" (#191).
- "Start FairShuffle when I sign in to Windows" now follows the switch on Windows' own Startup apps page, and ticking it switches the entry back on there too (#193).
- The "port in use" message says where to put another Redirect URI for an installed copy; the setup window says when a Client ID in the environment or a `.env` file wins over the one it saves; a settings file saved by Notepad with a byte order mark still reads (#195).

### Security

- The release workflow publishes only tags that point at a commit on main and never replaces a file already on a release (#197).

## [1.0.0] - 2026-12-18

The first full release (M9, final project).

### Added

- A per-user installer, `FairShuffle-1.0.0-setup.exe`: no admin rights, installs into `%LOCALAPPDATA%\Programs\FairShuffle`, adds a Start menu shortcut (desktop shortcut optional) and an uninstaller in Settings > Apps. FairShuffle runs like any Windows app, with no command prompt window (D15, #163).
- A first-run setup window that asks once for the Client ID of your own Spotify developer app, shows the Redirect URI to copy and starts the sign-in. "Set up FairShuffle..." in the tray menu and "Change Spotify app..." in Settings open it later (D17, #50).
- The release workflow publishes the installer, the portable zip and their SHA-256 checksums for each version tag, a full release from 1.0.0 on (#51).
- This changelog and a [privacy note](PRIVACY.md).

### Changed

- The README is now a guide for a new user: install, set up, shuffle and play.
- A `.env` file is only needed by developers; it still wins over the setup window when present.

## [0.9.0] - 2026-12-18

Visual polish (M8).

### Added

- FairShuffle's own icon, a die showing five, that turns white or near-black to match the taskbar; windows follow Windows' light and dark mode (#43, #44).
- A progress bar with the time left while a shuffle runs (#46).
- A Settings window with "Start FairShuffle when I sign in to Windows", off by default (#45, #173).
- An "Open in Spotify" button after a shuffle or Undo (#174).
- Screenshots and a demo GIF drawn from the real windows with made-up data (#48).

### Fixed

- Every control has a name Narrator reads, Tab goes through each window in reading order, and results are announced (#47).
- "Open in Spotify" was cut short in the 380-pixel picker; the picker now opens 440 wide and never narrower than its buttons (#48).

## [0.7.0] - 2026-12-18

Bug fixes and hardening (M7).

### Fixed

- When Spotify asks FairShuffle to slow down (429), it says how long to wait and sends nothing until then; a refused request (403) names the likely cause (#39, #40).
- A playlist edited somewhere else mid-shuffle, a dropped connection or a PC going to sleep stops the run with every song still there and offers Undo (#37, #38).
- The playlist is read fresh before a shuffle writes, not from the cache.
- Keep-order's mid-run check scales with the playlist; playlists of 10,000 songs are tested (#41, #108).
- A refused refresh token is deleted only while it is still the saved one.
- The Undo question offers keep-order mode, and singular wording is right (#126, #127).

### Security

- A full log and leak review passed (#42).

## [0.6.0] - 2026-12-18

True Shuffle (M6).

### Added

- **True Shuffle**, a tick box in the tray menu: the playlist playing in the Spotify app carries on in a Fisher-Yates order, keeping the song and the point it is at, without changing the playlist or adding anything to your library. Unticking it puts Spotify's shuffle back. Checked against the real Spotify app on a test playlist (17 of 17 checks) (#110 to #117).
- "Allow playback control..." for sign-ins made before the player's two extra permissions.

## [0.5.0] - 2026-10-25

Prototype (M5, pre-release).

### Added

- Shuffle, Undo and Cancel in the picker, the "Keep date added (slower)" box, questions before anything is lost and a notice when a shuffle is done.
- FairShuffle.exe, built with PyInstaller as one folder, and a CI job that publishes it as a pre-release zip for each version tag (issues #32 to #35).

## [0.4.0] - 2026-10-25

True shuffle engine (M4).

### Added

- A Fisher-Yates shuffle using Windows' secure random source.
- Two ways to write the new order: fast (replace in chunks of 100) and keep order (move one song at a time, so "date added" and local files stay).
- A backup of the order before every shuffle, Undo, and a read-back check after every write.
- A live test script, run against the real Spotify on a test playlist: 10 shuffles and an Undo, all verified (issues #24 to #31).

## [0.3.0] - 2026-10-21

See your playlists (M3).

### Added

- The playlist picker from the tray: every playlist you own or collaborate on, with item counts, search and Refresh (#18 to #23).
- A playlist items cache keyed on Spotify's snapshot ID.

## [0.2.0] - 2026-10-21

Connect to Spotify (M2).

### Added

- Sign in to Spotify with Authorization Code and PKCE through a loopback listener on `127.0.0.1`; no client secret anywhere (#10 to #17).
- The refresh token kept in Windows Credential Manager; the access token only in memory.
- "Signed in as" in the tray menu, and Sign out.
- The [Spotify setup guide](docs/spotify-setup.md).

## [0.1.0] - 2026-10-20

Creation (M1).

### Added

- The tray icon with About and Quit (#6).
- One copy per Windows user (#7).
- Rotating logs with tokens, codes, secrets and the home folder masked (#8).
- CI on Windows (lint, type check, tests) and a secret scan on every pull request (#4).

[Unreleased]: https://github.com/derekburnz/fairshuffle/compare/v1.4.0...HEAD
[1.4.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.4.0
[1.3.1]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.3.1
[1.3.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.3.0
[1.2.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.2.0
[1.1.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.1.0
[1.0.1]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.0.1
[1.0.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v1.0.0
[0.9.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.9.0
[0.7.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.7.0
[0.6.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.6.0
[0.5.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.5.0
[0.4.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.4.0
[0.3.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.3.0
[0.2.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.2.0
[0.1.0]: https://github.com/derekburnz/fairshuffle/releases/tag/v0.1.0
