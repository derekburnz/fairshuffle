# Privacy

FairShuffle runs on your PC and talks to one service: Spotify. It has no server of its own, no analytics, no telemetry and no ads, and it never sends anything about you to the people who make it.

## What FairShuffle sends to Spotify

Everything goes over HTTPS to `accounts.spotify.com` (signing in) and `api.spotify.com` (the Web API), through the Spotify developer app **you** registered, so Spotify sees your own app's Client ID. FairShuffle asks for these permissions when you sign in:

| Permission | Why |
|------------|-----|
| `playlist-read-private`, `playlist-read-collaborative` | List your playlists and read their songs |
| `playlist-modify-private`, `playlist-modify-public` | Write the shuffled order back, and Undo |
| `user-read-private` | Show "Signed in as" with your Spotify name |
| `user-read-playback-state`, `user-modify-playback-state` | True Shuffle: see what is playing and play the fair order in your Spotify app |

FairShuffle only changes the order of a playlist you pick and press Shuffle or Undo on. True Shuffle never changes a playlist and adds nothing to your library.

"Open in Spotify" opens `spotify:playlist:<id>` in the Spotify app, or `https://open.spotify.com/playlist/<id>` in your browser. The setup window opens the Spotify Developer Dashboard and FairShuffle's setup guide on GitHub only when you press their buttons.

## What FairShuffle keeps on your PC

| What | Where | Removed by |
|------|-------|------------|
| Your Spotify sign-in (refresh token) | Windows Credential Manager, under "FairShuffle" | Sign out in the tray menu |
| The access token | Memory only, for about an hour | Quitting FairShuffle |
| Your app's Client ID and your settings | `%APPDATA%\FairShuffle\settings.json` | Deleting the file |
| The order of each playlist before its last shuffle, for Undo | `%APPDATA%\FairShuffle\backups` | Deleting the folder |
| Logs | `%LOCALAPPDATA%\FairShuffle\logs` (rotated, a few MB at most) | Deleting the folder |
| Start with Windows, when ticked | One value under `HKEY_CURRENT_USER\...\CurrentVersion\Run` | Unticking it, or uninstalling |

Tokens, sign-in codes, your Client ID and your home folder path are masked before any line reaches the log, and playlist names and your Spotify name are never logged. Uninstalling FairShuffle removes the app and the start with Windows entry; sign out first to remove the saved sign-in, then delete the two FairShuffle folders above if you want nothing left.

## Your Spotify developer app

Because each user registers their own free Spotify app, your sign-ins never pass through anyone else's app. Spotify's own [privacy policy](https://www.spotify.com/legal/privacy-policy/) covers what Spotify does with the requests.

Questions or concerns: open an issue at https://github.com/derekburnz/fairshuffle/issues.
