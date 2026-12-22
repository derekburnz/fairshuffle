# FairShuffle

**A true shuffle for Spotify, in your Windows system tray.**

<a href="https://github.com/derekburnz/fairshuffle/releases/latest/download/FairShuffle-Setup.exe"><img src="https://img.shields.io/badge/Download_for_Windows-2ea44f?style=for-the-badge" alt="Download for Windows" height="40"></a>

Spotify's own shuffle is not a plain random shuffle, so the same songs keep coming up. FairShuffle gives your playlists a fair one: every order is equally likely.

![FairShuffle playing a playlist in order, then in a fair random order once True Shuffle is turned on, then shuffling the playlist itself](docs/screenshots/demo.gif)

## Install

Press **Download for Windows** at the top, then run the file. FairShuffle opens when it's done. No admin rights needed.

If Windows says "Windows protected your PC", pick **More info**, then **Run anyway**. The app isn't code signed yet. If Smart App Control blocks it, see [Windows blocks FairShuffle](docs/how-to-use.md). Code signing is on its way: see the [code signing policy](docs/code-signing-policy.md).

You need Windows 10 or 11 (64-bit) and Spotify Premium.

## Connect it to Spotify (once, about five minutes)

Spotify only answers apps it knows, so FairShuffle uses a free developer app that you create in your own Spotify account. The window that opens the first time walks you through it: create the app, paste its Client ID, press **Save** and approve the sign-in. Stuck? See the [setup guide](docs/spotify-setup.md).

## Use it

- **True Shuffle:** turn on the switch and play any playlist you made or collaborate on. It plays in Spotify in a fair random order, and the playlist itself never changes.
- **Shuffle a playlist:** pick one and press **Shuffle** to save a new random order in the playlist, for any device. Play it from track 1 with Spotify's shuffle off. **Undo** puts the old order back.

The [full guide](docs/how-to-use.md) covers everything else, including settings, updates and what to do if something goes wrong.

## More

[Changelog](CHANGELOG.md) · [Privacy](PRIVACY.md) · [How it's built](docs/architecture.md) · [Build it yourself](docs/development.md) · [Design decisions](docs/planning/DECISIONS.md)

[![CI](https://github.com/derekburnz/fairshuffle/actions/workflows/ci.yml/badge.svg)](https://github.com/derekburnz/fairshuffle/actions/workflows/ci.yml)
[![Secret scan](https://github.com/derekburnz/fairshuffle/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/derekburnz/fairshuffle/actions/workflows/secret-scan.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Built with Python and PySide6. The Spotify logo is a trademark of Spotify AB, used as its [design guidelines](https://developer.spotify.com/documentation/design) ask; the MIT license doesn't cover it.
