# Privacy

FairShuffle runs on your PC and talks to Spotify, plus GitHub to look for updates. It has no server of its own, no analytics, no telemetry and no ads, and it never sends anything about you to the people who make it.

## What FairShuffle sends to Spotify

Everything goes over HTTPS to `accounts.spotify.com` (signing in) and `api.spotify.com` (the Web API), through the Spotify developer app **you** registered, so Spotify sees your own app's Client ID. Cover pictures (playlists, albums and podcasts) come from Spotify's image servers (`scdn.co` and `spotifycdn.com`) without your sign-in. FairShuffle asks for these permissions when you sign in:

| Permission | Why |
|------------|-----|
| `playlist-read-private`, `playlist-read-collaborative` | List your playlists and read their songs |
| `playlist-modify-private`, `playlist-modify-public` | Write the shuffled order back, and Undo |
| `user-read-private` | Show "Signed in as" with your Spotify name |
| `user-read-playback-state`, `user-modify-playback-state` | True Shuffle, Now playing and Play: see what is playing and on which device, and play a playlist or the fair order in your Spotify app |

FairShuffle only changes the order of a playlist you pick and press Shuffle or Undo on. True Shuffle never changes a playlist and adds nothing to your library.

"Open in Spotify" opens `spotify:playlist:<id>` in the Spotify app, or `https://open.spotify.com/playlist/<id>` in your browser. The Play button starts the Spotify app already on your PC when it isn't running, and hides its window from the taskbar. To know whether it is running, it looks for `Spotify.exe` in Windows' list of running programs. The setup window opens the Spotify Developer Dashboard and FairShuffle's setup guide on GitHub only when you press their buttons.

## What FairShuffle asks GitHub

To find updates, FairShuffle asks GitHub's public API (`api.github.com`) for the newest release of FairShuffle: when you open it (at most once an hour while it runs, or once every five minutes after a failed check), about once a day while it stays in the tray (again within the hour if a check failed) and whenever you ask for it (**Check for updates** in the tray menu or the picker, or the buttons in the updates window). The request carries no sign-in and nothing about you or your Spotify account, only "FairShuffle" and its version number, which GitHub requires; GitHub sees your IP address as it does for any web page. To stop the automatic checks, untick **Check for updates automatically** in Settings. If you pick **Update now**, FairShuffle downloads the installer from that release on `github.com` (which hands the download to `objects.githubusercontent.com` or `release-assets.githubusercontent.com`), checks its size and SHA-256 checksum against the ones GitHub publishes for the release and runs it. The checksum comes from the same GitHub release, so it catches a damaged or cut-off download but doesn't prove who made the file; the installer is not code signed yet. GitHub's [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement) covers what GitHub does with the requests.

## What FairShuffle keeps on your PC

| What | Where | Removed by |
|------|-------|------------|
| Your Spotify sign-in (refresh token) | Windows Credential Manager, under "FairShuffle" | Sign out in the tray menu |
| The access token | Memory only, for about an hour | Quitting FairShuffle |
| Your app's Client ID and your settings, including when FairShuffle last checked for updates | `%APPDATA%\FairShuffle\settings.json` | Deleting the file |
| A downloaded update's installer, until the next update replaces it | `%LOCALAPPDATA%\FairShuffle\updates` | Deleting the folder |
| The order of each playlist before its last shuffle, for Undo | `%APPDATA%\FairShuffle\backups` | Deleting the folder |
| Logs | `%LOCALAPPDATA%\FairShuffle\logs` (rotated, a few MB at most) | Deleting the folder |
| Start with Windows, when ticked | One value under `HKEY_CURRENT_USER\...\CurrentVersion\Run` | Unticking it, or uninstalling |

Tokens, sign-in codes, your Client ID and your home folder path are masked before any line reaches the log, and playlist names and your Spotify name are never logged. Uninstalling FairShuffle removes the app and the start with Windows entry; sign out first to remove the saved sign-in, then delete the two FairShuffle folders above if you want nothing left.

## Your Spotify developer app

Because each user registers their own free Spotify app, your sign-ins never pass through anyone else's app. Spotify's own [privacy policy](https://www.spotify.com/legal/privacy-policy/) covers what Spotify does with the requests.

Questions or concerns: open an issue at https://github.com/derekburnz/fairshuffle/issues.
