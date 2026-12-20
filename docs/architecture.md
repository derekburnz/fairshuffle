# FairShuffle architecture

How the app is put together: its parts, the threads they run on, the sign-in and shuffle flows and where data lives. This started as section 3 of [`planning/ROADMAP.md`](planning/ROADMAP.md) (approved 2026-10-09) and is kept in step with the code from milestone M1 on.

## What exists today

M1 (v0.1.0) built the app's frame, M2 (v0.2.0) added signing in to Spotify and M3 (v0.3.0) added the playlist picker. M4 (v0.4.0) added the shuffle itself under `shuffle/` and the backups, checked against the real Spotify with `scripts/live_shuffle_test.py`. M5 wires it into the picker: Shuffle, Undo, Cancel, the "Keep date added (slower)" box and the completion notice (#32). Everything else in this document is the plan for the milestones after it.

| Module | What it does now |
|--------|------------------|
| `__main__.py` | Parses `--version`, then starts the app |
| `app.py` | Starts logging, builds the `QApplication`, runs the single-instance guard and shows the tray icon. The first copy holds a lock file in the user's temp folder and listens on a per-user local socket (a named pipe on Windows); a later launch connects, hangs up and exits, and the first copy brings the picker forward (or the setup window, or a tray message when neither can show yet). A start by the user opens the picker once signed in; a start with `--background` (the start with Windows entry) stays in the tray, and a quiet later launch exits without telling the first copy (V1-9). The guard fails open: if the lock can't be used, the app still starts |
| `config.py` | Reads `SPOTIFY_CLIENT_ID` and `SPOTIFY_REDIRECT_URI`: the environment first, then a `.env` (the gitignored one in a source checkout, P2-3, or one next to FairShuffle.exe, P5-4), then the Client ID the setup window saved in settings.json (D17 A, #50). With none of those it stops with a message that points at "Set up FairShuffle" in the tray menu, and the setup window says when an environment or .env Client ID will win over the one saved there (v1.0.1); a Redirect URI that isn't `http://127.0.0.1` with a port is refused. Masks the Client ID as soon as it is read; tests point it at a `.env` that doesn't exist (M2, M9) |
| `ui/icons.py` | FairShuffle's icon, a die showing five, drawn in code: `app_icon()` (white face on a blue tile, for windows and the .exe) and `tray_icon()` (a one-colour glyph with the pips cut out, white on a dark taskbar and near-black on a light one). `taskbar_is_light()` reads `SystemUsesLightTheme`; the tray checks it every 2 seconds and on Qt's colour scheme signal. `scripts/make_icons.py` writes the same drawings to `assets/icons/` (M8) |
| `ui/tray.py` | Tray icon (the die glyph from `ui/icons.py`, matched to the taskbar colour, #43 and #44), tooltip and menu. The menu starts with a greyed-out account line ("Signed in as ...", "Not signed in to Spotify", "Your Spotify sign-in has expired") and one account action (Sign in, Cancel sign-in, Sign out, Sign in again or Try again), then About and Quit. Account messages appear once as tray notifications. A sign-in saved before the player, without the playback scopes, adds "Allow playback control" under the account action; it runs the browser sign-in again (P6-02, M6). While signed in the menu also has "Shuffle a playlist", and a left-click on the icon opens the picker instead of the menu (D11 B, M3). When a shuffle has changed a playlist, a notification says "Shuffled <name>" with the tip to play it from track 1 with Spotify's shuffle off and sort by Custom order; a finished Undo says the order is back, and a run that stopped after it may have changed the playlist points at Undo, in case the picker is hidden (M5) |
| `ui/settings_window.py` | The Settings window from the tray menu's "Settings" item (#45): "Start FairShuffle when I sign in to Windows" and "Keep date added when shuffling (slower)", each with a note under it. Changes apply at once, as in Windows' own Settings; Close or Esc hides it. The keep-order box stays in step with the picker's through `ShuffleController.keep_date_added_changed`, and the start box is read from the registry each time the window opens. From source the start box is greyed out and says only the built FairShuffle.exe can start with Windows (M8) |
| `ui/setup_window.py` | The first-run setup window (D17 A, #50): three short steps to register the user's own free Spotify app, a button for the Developer Dashboard, the Redirect URI to copy, and a box for the Client ID with Save. It opens by itself the first time FairShuffle finds no Client ID, then from the tray's "Set up FairShuffle" item and the Settings window's "Change Spotify app" button. Save checks the ID, keeps it in settings.json, masks it for the log and starts the browser sign-in. It only opens two fixed https pages (the dashboard and the setup guide) (M9) |
| `ui/true_shuffle.py` | `TrueShuffleController`, behind the "True Shuffle" tick box in the tray menu (P6-04, M6). Ticking it deals the playlist playing in the user's Spotify app a fair order through `shuffle/session.py` on Qt's thread pool; unticking goes back to normal play. A sign-in without the playback scopes is pointed at "Allow playback control". While on, it looks at Spotify every 5 s: it sets a one-shot timer for the end of the song playing out, so the order takes over at the song's end with no jump (V1-5), lets a song that came on first play out instead, and deals a fresh order for any playlist the user starts in Spotify (V1-6). Albums, podcasts and playlists it can't read leave it on and waiting. Messages appear once as tray notifications; a refusal (no Spotify app open, not Premium, a device that takes no commands, rate limits, an expired sign-in) shows its own message under "True Shuffle couldn't start", "couldn't take over" or "couldn't turn off" (P6-06) |
| `ui/picker.py` | The playlist picker window (D11 B, 440 x 600 since the V1-3 clean layout, and never narrower than its buttons need since #48, `docs/screenshots/picker-window.png`): the True Shuffle switch on a card at the top (V1-3; the same `TrueShuffleController` as the tray's tick box, so both always agree, with the word On or Off and a line saying what is happening; hidden while signed out), a "Your playlists" heading, search box (plain text, any case), the playlists, a summary or status line with the Spotify logo beside it, and Refresh, Undo and Shuffle buttons (Shuffle is the window's default button, which Windows 11 fills with the accent colour). Who is signed in shows in the tray menu and the keep-order choice lives in Settings (V1-3). Each row draws the playlist's cover (40 pixels, corners rounded 4 pixels, shrunk and never cropped, a plain square until it arrives or when there is none; V1-2) with the name above a smaller, dimmer item count. The Spotify logo, black on a light window and white on a dark one, opens the selected playlist in Spotify, as Spotify's design guidelines ask of apps that show its cover art. Rows have a fixed height, names too long for the row end in an ellipsis with the full name in the tooltip, and each row gives screen readers its name and count. Names are only ever shown as plain text: the labels are set to plain text and the tooltip is our own HTML with the name escaped, since a collaborator can name a playlist `<img src=...>`. When there is nothing to list, the list's space says why (`docs/screenshots/picker-states.png`): no playlists you can edit yet (with what to do), a first load that failed (press Refresh), or a search with no match. A failed Refresh keeps the last list and says it is from before. Thousands of playlists fill the list in one model update, and while a search narrows it the status line reads "Showing 12 of 1,204 playlists". Down from the search box moves into the list and Esc hides the window; closing only hides it, so search and selection are kept (M3). Shuffle runs on the selected playlist; Undo is enabled when that playlist has a backup. While a run goes, the status line shows its progress ("Shuffling “Road Trip”… 12 of 59 steps"), Cancel appears and the other buttons wait. A dialog asks when fast mode would drop local files (Use keep-order mode, Shuffle fast anyway, Cancel; P4-2), when a fast Undo would remove songs added since or local files (Use keep-order mode, Undo anyway, Cancel; #126), and when a run stopped after something may have been written (Undo now, Leave it; the Undo uses the mode that was running). Everything else is said in the status line (M5). While a run goes, a progress bar under the line fills as Spotify confirms each write (a moving bar until the run knows its steps), and the line adds the time left from the pace so far once 3 steps and 2 seconds have passed (#46, M8). "Open in Spotify" opens whichever playlist is selected, shuffled or not, and waits while a run goes (#174, V1-8) |
| `ui/a11y.py` | Screen reader help (#47): `announce()` asks Narrator to read a line that changes away from the focus, through Qt's announcement event (polite, so it waits its turn). The picker announces how a run ended, why its list is empty and a failed load (once, not on every keystroke); the Settings window announces a refused start with Windows change. Progress steps are not read out. Every control has a name Narrator reads and Tab visits them in reading order, which `tests/unit/test_accessibility.py` checks (M8) |
| `ui/links.py` | Opens a playlist in Spotify for the picker's "Open in Spotify" button (#174): `spotify:playlist:<id>` for the app, then `https://open.spotify.com/playlist/<id>` when no app takes it. Only those two fixed forms, and only for a base62 ID; no API call (M8) |
| `ui/shuffle.py` | `ShuffleController`: starts one shuffle or Undo at a time on Qt's thread pool with the signed-in client and a shared items cache, relays the runner's progress to the main thread through a Qt signal and reports how each run ended. Holds the "Keep date added" choice and saves it. Signing out cancels a run and empties the cache; Quit cancels a run and waits up to 10 seconds before the account closes the connection (M5) |
| `ui/playlists.py` | Loads the playlists behind the picker on Qt's thread pool, like `ui/account.py`: asks `GET /me` for the user ID once per sign-in, then lists the editable playlists. While a refresh runs, or after one fails, the last list stays on show. Signing out drops the list, and a generation number drops any result that arrives after a sign-out or a newer refresh. Errors show FairShuffle's own messages; a bug of ours shows a fixed sentence and is logged by class name only (M3) |
| `ui/account.py` | The account behind the menu. At start it resumes a saved sign-in without the browser. Sign in, sign out and the `/me` lookup run on Qt's thread pool and report back through a signal, so the tray never freezes. A result that arrives after the user moved on is dropped. The display name is shown, never logged (M2). The status says whether the sign-in has the playback scopes; a resume without them says once that the player needs one more sign-in, and a sign-in that is cancelled or fails picks the saved sign-in back up instead of signing out (M6). Sign out first ends the old sign-in (`SpotifyAuth.end()`), waiting for any refresh another worker is in the middle of, so a playlist load still running can't save a new token after the delete and sign the account back in at the next start (M3) When Spotify ends the sign-in while the app runs (a worker's refresh gets `invalid_grant`), `SpotifyAuth.on_ended` tells the account, which drops the client and shows "Sign in again" instead of a stale "Signed in as"; saving a new Client ID while a browser sign-in waits cancels that attempt and starts a new one with the new ID; a refresh Spotify refuses with `invalid_client` opens setup instead of "Try again" (v1.0.1) |
| `ui/about.py` | About box with version, license and source link |
| `ui/updates.py` | Check for updates (V1-4). `UpdateController` runs the GitHub check and the download on Qt's thread pool and reports each stage; `UpdateWindow` shows the answer: up to date, a newer version with **Update now** (installed copies) or **Open download page** (portable zip or source), download progress with Cancel, or what went wrong. Update now waits while a shuffle or Undo runs. A quiet check runs a minute after start and then hourly looks whether a day has passed since the last one (kept in settings.json); a newer version found that way shows one tray notification per version, and clicking it opens the window. The Settings window's "Check for updates once a day" box turns the quiet check off |
| `update/release.py` | Asks `api.github.com/repos/derekburnz/fairshuffle/releases/latest` with no token (newest full release; never a draft or pre-release) and reads the reply as untrusted: the tag must be `vX.Y.Z`, the installer the one asset named `FairShuffle-X.Y.Z-setup.exe` at this repo's own download link, its size sane and its digest a SHA-256. Versions compare as numbers (V1-4) |
| `update/installer.py` | Downloads the installer to `%LOCALAPPDATA%\FairShuffle\updates` as `.part`, following redirects only over https to `github.com`, `objects.githubusercontent.com` and `release-assets.githubusercontent.com`; checks the size and the SHA-256 against GitHub's asset digest and the release's `.sha256` file (which must agree), then renames it. Starts it with `/SILENT /SP- /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RELAUNCH=1`, after which the app quits. `hold_running_mutex()` holds the named mutex `FairShuffle.Running` for the life of the app; `packaging/fairshuffle.iss` waits up to 30 seconds for it to go before replacing files, and with `/RELAUNCH=1` starts the new FairShuffle when done. Only a copy with Inno Setup's `unins000.exe` beside it updates itself (V1-4) |
| `auth/pkce.py` | Makes the one-time values for a PKCE sign-in (RFC 7636): a 43-character `code_verifier` and a `state` from the `secrets` module, and the S256 `code_challenge`. `state` is compared in constant time. Pure functions, no I/O (M2) |
| `auth/loopback.py` | One-shot web listener for Spotify's sign-in callback. Reads and checks the Redirect URI (`http://127.0.0.1` with a port, never `localhost`), binds to 127.0.0.1 only (exclusively on Windows), answers on that path only, checks `state` before anything else, returns the code and stops after the first callback or a timeout (five minutes by default). It serves no files and never logs a request line, because the query holds the code (M2) |
| `auth/oauth.py` | Spotify's token endpoint over requests (D9): builds the authorize URL with the four playlist scopes, `user-read-private` for the profile name (P2-4) and the two playback scopes for the player (P6-02), swaps the code plus `code_verifier` for tokens, refreshes and keeps the old refresh token when Spotify sends no new one. `SpotifyAuth` holds one run's sign-in, shared by worker threads under a lock: it refreshes a minute before the access token runs out, and on a 401 refreshes once and sends the call again. It sends the token only to `https://api.spotify.com`, refuses a session with certificate checks off, and once Spotify ends the sign-in no other thread asks again. `400 invalid_grant` is never retried: the saved token is removed and `SignInRequired` is raised. No client secret, no redirects on token calls, every code and token masked, errors quote only Spotify's short error code (M2) |
| `auth/sign_in.py` | One browser sign-in: makes the PKCE values, binds the listener before opening the browser, waits for the callback and swaps the code for tokens. `cancel()` works from any thread (M2) |
| `auth/token_store.py` | Saves, loads and deletes the Spotify refresh token in Windows Credential Manager through keyring (D10), under service `FairShuffle`, account `spotify-refresh-token`. Registers every token it sees with `mask_secret()`; its errors never quote a token or carry the store's own exception. Credential Manager is per Windows user, not per app, so any program running as that user could read the entry; that is the accepted limit of D10. Tests get an in-memory store, and outside it keyring's fail backend, so no test or child process can reach the real one (M2) |
| `spotify/client.py` | Sends every Web API call through `SpotifyAuth`. Waits and retries on 429 (`Retry-After`, or backoff when it is missing) but hands `QUOTA_EXCEEDED` and waits over a minute back as `RateLimited`, whose message says how long to wait ("Try again in about 10 minutes"), and then sends nothing more until that time has passed, so a storm of 429s cannot grow (#39). Backs off on 5xx and dropped connections for reads only: a change such as a reorder is retried only when it surely never took effect (a 429, or a connection that never opened), and otherwise `SpotifyUnavailable(may_have_applied=True)` tells the caller to re-read the playlist first. Maps 403 to `NotOwner` for playlists and `AccessDenied` elsewhere; the `AccessDenied` message names the likely causes, since Spotify documents no 403 reasons: the account is missing from the app's User Management list, or the app owner's Premium has lapsed or was renewed only hours ago (#40). Follows only `https://api.spotify.com/v1/` links, never follows a redirect, shows `{id}` in place of any ID in a log line, refuses paths with `..`, a backslash, an encoded dot, slash or backslash (`%2e`, `%2f`, `%5c`) or control characters and never logs a query string or body (M2) |
| `spotify/ratelimit.py` | Reads `Retry-After` and the `QUOTA_EXCEEDED` body, and gives the exponential backoff with full jitter (a random wait up to 1, 2, 4... seconds, capped at 30) used when Spotify gives no wait (M2) |
| `spotify/profile.py` | Reads `display_name` from `GET /me` for the menu, with control and direction characters removed and long names cut (M2), and the user's `id`, which playlists name as their owner (M3) |
| `spotify/playlists.py` | Lists the playlists FairShuffle can reorder: `GET /me/playlists` in pages of 50. Spotify's `next` link only says another page exists: FairShuffle asks for the same path at the next offset itself, so a reply can't choose what is fetched or logged. A page without an items list, one that holds more than 50 or is short but claims a next page, or more than 2,000 pages, is refused rather than handing back part of the list. Keeps playlists the user owns or that are collaborative, skips malformed entries, IDs that aren't plain base62 and `snapshot_id`s that aren't up to 256 printable ASCII characters, cuts names past 500 characters, reads the count from `items.total` (never the deprecated `tracks.total`) and logs only how many it found, never a name. Reads a playlist's items from `GET /playlists/{id}/items` the same way, with `additional_types=track,episode`: songs, episodes, local files and items that are no longer available all keep their position, because reorders move items by position. Reads `item`, never the deprecated `track`; a URI that isn't a printable `spotify:` URI of at most 1,000 characters counts as unavailable (M3) |
| `spotify/cache.py` | Keeps each playlist's items in memory with the `snapshot_id` they were read at. While `GET /me/playlists` still reports that `snapshot_id`, the items are handed back without a single item call. Holds at most 50 playlists and 50,000 items in all (least recently used goes first, and a bigger playlist is not kept), belongs to one sign-in (a different client drops everything), stops a read under way from storing after `clear()` or `forget()`, is safe to share between worker threads and never writes to disk. Callers pass a `Playlist` from a fresh read, never a `snapshot_id` they saw before reading the items. Nothing reads items in M3, so the M4 shuffle wires it in and calls `clear()` at sign-out and `forget()` after each shuffle (M3) |
| `spotify/player.py` | Reads and controls playback in the user's Spotify app over Spotify Connect: `GET /me/player` (204 means nothing is playing), `/me/player/devices` and `/me/player/queue` (the next 20 songs at most, ads left out), then shuffle on or off, play a playlist from an offset or a list of track and episode URIs, resume, pause, next and previous. `controllable_device()` reports no active device or a restricted one before any command is sent. Spotify documents no player reason codes any more, so 404 or `NO_ACTIVE_DEVICE` maps to `NoActiveDevice`, 403 `PREMIUM_REQUIRED` to `PremiumRequired` and any other 403 to `PlayerRefused`; the live test (#117) checks them. Play refuses local files, other URI kinds and odd device IDs before sending. Device names and what is playing stay out of logs and reprs, and cover art links are kept only when they are https on Spotify's image hosts (`scdn.co`, `spotifycdn.com`) (M6) |
| `ui/covers.py` | `CoverLoader` (V1-2): downloads a playlist's cover only when the picker draws its row, on Qt's thread pool, at most 4 at a time, and keeps it in memory, shrunk to 120 pixels (640 for the now playing panel's big cover), for as long as FairShuffle runs. `fetch_cover` only fetches https links on Spotify's image hosts, sends no sign-in token, follows no redirects, stops past 1 MB and drops anything that isn't an image Qt can read. Links are never logged. A cover that failed is asked for again when a new list arrives |
| `ui/now_playing.py` | The now playing panel on the right of the picker (V1-10). `NowPlayingController` reads `GET /me/player` every 2 s, only while the panel is on screen, and `GET /me/player/queue` only when the song changes, after a button press or every eighth look. Previous, Play or Pause and Next go to the active device through `spotify/player.py`, then it looks again 0.4 s later, because Spotify doesn't promise the order of player commands. `NowPlayingPanel` shows the cover, title, artist, a time bar that moves on its own between looks, the three buttons, Up next and the Spotify logo, which opens the song in Spotify. Song names stay out of logs and reprs |
| `ui/switch.py` | `ToggleSwitch` (V1-3): an on/off switch drawn like Windows 11's, filled with the accent colour when on and an outline when off; a checkable button, so Space toggles it and screen readers hear its name and state |
| `ui/spotify_logo.py` | Spotify's full logo (icon and wordmark) from the 2024 logo pack on developer.spotify.com, embedded unchanged as SVG and drawn black or white at 70 pixels wide or more (V1-2). A Spotify trademark, not under the MIT license |
| `spotify/images.py` | Picks a cover link from Spotify's `images` list (up to three, widest first, sizes sometimes null): the smallest at least the size asked for, else the largest. Only https links on `scdn.co` or `spotifycdn.com` are kept. The links expire within a day, so they are never saved (V1-2) |
| `spotify/models.py` | Plain dataclasses the rest of the app uses instead of Spotify's JSON: `Playlist` (id, name, owner, collaborative, `snapshot_id`, item count or None, and the temporary cover link, left out of equality) and `PlaylistItem` (position, URI or None, track or episode, local file flag) (M3) |
| `shuffle/engine.py` | Fisher-Yates: walks the list from the end and swaps each position with one from 0 up to itself, so all n! orders are equally likely, with `secrets.SystemRandom` as the random source. A chi-square test over 24,000 shuffles checks every order of four comes up equally often, and proves the common "swap with any position" mistake fails it (M4) |
| `shuffle/planner.py` | Turns the shuffled order into writes before any call (D12). Fast: replace with the first 100 URIs, then add 100 at a time; local files and items with no URI can't be written, so they are counted for the "ask first" dialog (P4-2), and an order with nothing writable is refused. Keep-order: one reorder move per position from the top, at most n - 1, none for an entry already in place, entries named by position so duplicates move correctly (M4) |
| `shuffle/session.py` | True Shuffle (P6-04, M6): `start()` reads the playlist playing now (one the user owns or collaborates on), deals the rest of it with Fisher-Yates, leaving out the song on now, and turns Spotify's shuffle off; the song on is not touched. `hand_over()` runs just before that song ends and sends the order to the Spotify app as a list of songs to play from its first song (P6-01a: nothing is added to the library). Spotify starts a song list at 0 s whatever `position_ms` says (live test run 5), so handing over mid song made it jump back; at the song's end there is nothing to jump (V1-5). `look()` sorts what Spotify plays for the toggle, and `adopt()` lets a song that came on first play out instead. Spotify doesn't guarantee the order of player commands, so after the hand over it reads the state back and sends the play again until our first song is on. `MAX_SONGS` (1,000, the largest list the live test #117 tried) caps the list with a fair sample. Turning it off restores Spotify's shuffle and, after the hand over, plays the original playlist from the song on now, then reads back and sends the shuffle setting again until Spotify reports it (#161). The playlist itself is never changed; counts only in the log |
| `shuffle/runner.py` | Runs a shuffle or an Undo on a worker thread without Qt: reads the `snapshot_id`, the items (straight from Spotify, never from the cache, since a `snapshot_id` read can lag a write; the read refills the cache, #109) and the `snapshot_id` again, stops if they differ, shuffles, saves and checks the backup, then sends the writes paced at 20 a second with progress. Keep-order moves carry the latest `snapshot_id`, cancel works between moves and the playlist is read back every 50 moves (or every tenth of the playlist when that is more, so at most about ten checks a run and reads that grow linearly, #108) to catch another editor; fast mode can't stop halfway without leaving the playlist short, so cancel only works before its first write. Any failure once a write may have landed ends the run with Undo offered rather than a guess. Then it reads the playlist back and verifies it. Undo writes the newest backup back in the chosen mode without saving a new one. The cache forgets the playlist after any write (M4) |
| `shuffle/verify.py` | After the last write, compares the playlist as read back with what the plan meant to leave: the same songs as a multiset, the same count and the planned order. The result holds counts only, never URIs (M4) |
| `spotify/errors.py` | The errors the app shows the user: `SignInRequired`, `AccessDenied`, `NotOwner`, `RateLimited`, `SpotifyUnavailable` and `RequestRejected`. Messages quote only the status and Spotify's reason code (M2). Each error also carries that reason code as `reason`, and the player adds `NoActiveDevice`, `PremiumRequired`, `DeviceRestricted` and `PlayerRefused` under `PlayerError` (M6) |
| `storage/settings.py` | Reads and saves `%APPDATA%\FairShuffle\settings.json`: the "Keep date added" choice, the user's Client ID (D17), whether to check for updates once a day and when it last did (V1-4). A missing or damaged file gives the defaults (fast mode, D12), and a failed save is logged without the path (M5) |
| `storage/startup.py` | Start with Windows (#173): adds or removes a `FairShuffle` value holding the quoted path of FairShuffle.exe and `--background` (so a start at sign-in stays in the tray, V1-9) under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, which needs no admin rights and shows on Windows' Startup apps page. The registry is the record, so the two never disagree; an entry for another copy counts as off. Only the frozen build can turn it on. Switching it off on Windows' Startup page sets a flag under `Explorer\StartupApproved\Run` instead of deleting the value, so the box reads that flag too and turning it on clears it; paths compare without letter case (v1.0.1). An entry saved by 1.1 or older, the path alone, still counts as on, and `refresh_entry()` adds the flag at the next start without touching Windows' own switch. Logs only on or off and an error's class name, never the path (M8) |
| `storage/paths.py` | Finds `%LOCALAPPDATA%\FairShuffle` (logs) and `%APPDATA%\FairShuffle` (backups, settings) |
| `storage/backups.py` | Saves a playlist's order before every shuffle to `%APPDATA%\FairShuffle\backups` (D13): playlist ID, `snapshot_id`, time and each entry's URI, kind and local-file flag, nothing about the account. Writes a temp file and swaps it in, reads it back and checks it, and keeps the newest 10 per playlist. Refuses damaged, oversized or tampered files and playlist IDs that aren't plain base62, and logs no path. Gives the reorder target for a keep-order Undo (M4) |
| `storage/logging_setup.py` | Rotating log files (1 MB, five old files kept). Before a line is written, Authorization headers, Bearer tokens, `code` and any field whose name ends in `token`, `secret`, `verifier` or `client_id` are masked in any letter case, along with exact values such as the Client ID that code registers with `mask_secret()`. The home folder is written as `%USERPROFILE%` so the Windows user name stays out of paths under it. Qt's own warnings and uncaught errors go to the same file |

## Components (planned for M1 to M9)


```
              Windows notification area (hidden icons flyout)
                                 |
  +------------------------------v-------------------------------+
  | fairshuffle.ui        tray.py  picker.py  progress.py         |
  | (PySide6, main thread) about.py  theme.py                     |
  +------+--------------------+-------------------+---------------+
         | Qt signals         | Qt signals        |
  +------v----------+  +------v---------------+  +v----------------------+
  | fairshuffle.auth|  | fairshuffle.shuffle  |  | fairshuffle.storage   |
  | pkce.py         |  | engine.py   (pure)   |  | paths.py              |
  | loopback.py     |  | planner.py  (pure)   |  | settings.py           |
  | oauth.py        |  | runner.py   (worker) |  | backups.py            |
  | token_store.py  |  | verify.py   (pure)   |  | logging_setup.py      |
  +------+----------+  +------+---------------+  +-----------------------+
         |                    |
  +------v--------------------v-----------------+
  | fairshuffle.spotify                         |
  | client.py  playlists.py  models.py          |
  | errors.py  ratelimit.py                     |
  +---------------------+-----------------------+
                        | HTTPS
         accounts.spotify.com     api.spotify.com

  Refresh token -> Windows Credential Manager via keyring (service "FairShuffle")
```

## Repository layout (planned; M1 has `app.py`, `ui/tray.py`, `ui/about.py` and `storage/`)

```
fairshuffle/
  CLAUDE.md  README.md  LICENSE (MIT)  CHANGELOG.md
  pyproject.toml  uv.lock  .python-version
  .gitignore  .env.example
  .claude/   settings.json  hooks/format_python.py  agents/  skills/
  .github/   workflows/ci.yml  workflows/secret-scan.yml  ISSUE_TEMPLATE/  pull_request_template.md
  .pre-commit-config.yaml   gitleaks, ruff and hygiene hooks before every commit (D23)
  docs/      planning/  architecture.md  spotify-setup.md  screenshots/ (scripts/make_screenshots.py draws them)
  assets/    icons/ (original tray icon, light and dark)
  src/fairshuffle/
    __init__.py         version string
    __main__.py         entry point for python -m fairshuffle and the fairshuffle.exe launcher
    app.py              starts logging, builds QApplication, single-instance guard, wires modules together
    config.py           reads SPOTIFY_CLIENT_ID and SPOTIFY_REDIRECT_URI (env, .env, then settings.json)
    ui/
      tray.py           QSystemTrayIcon, menu, tooltip, notifications
      picker.py         playlist picker (shape decided in D11)
      progress.py       progress and cancel while a shuffle runs
      about.py          About dialog (version, license, Spotify attribution)
      theme.py          follows Windows light or dark mode (Phase 7)
    auth/
      pkce.py           code_verifier, S256 code_challenge, state (pure functions)
      loopback.py       one-shot HTTP listener on 127.0.0.1 for the sign-in callback
      oauth.py          authorize URL, code exchange, refresh, invalid_grant handling
      token_store.py    save, load and delete the refresh token (D10)
    spotify/
      client.py         HTTP session: auth header, 401 refresh-and-retry, error mapping
      ratelimit.py      pacing, Retry-After, both 429 shapes, backoff for 5xx and drops
      playlists.py      list playlists, read items, reorder, replace
      models.py         dataclasses: Playlist, PlaylistItem, Snapshot
      errors.py         SignInRequired, NotOwner, RateLimited, SpotifyUnavailable
    shuffle/
      engine.py         Fisher-Yates with secrets.SystemRandom (random source injectable for tests)
      planner.py        target order into a list of reorder (or replace) operations
      runner.py         applies a plan in a worker thread with progress, cancel and snapshot tracking
      verify.py         re-reads the playlist and proves nothing was lost or duplicated
    storage/
      paths.py          %APPDATA%\FairShuffle and %LOCALAPPDATA%\FairShuffle
      settings.py       settings.json (no secrets)
      backups.py        backup before every shuffle, restore for undo (D13)
      logging_setup.py  rotating log files with a redaction filter
  tests/
    conftest.py         shared fixtures, fake client ID, in-memory keyring
    fakes/
      fake_spotify.py   in-memory playlist API: paging, snapshot_id, reorder and replace semantics, 429 injection
    fixtures/           recorded JSON responses with all tokens redacted (no "token" in file names)
    unit/               one test file per module, for example test_pkce.py, test_engine.py
    integration/        runner plus fake_spotify end to end, loopback listener with a local client
```

## Threads (why the UI never freezes)

Qt draws the tray and windows on the main thread. Anything that waits on the network (sign-in, listing playlists, a shuffle) runs in a worker from `QThreadPool` and reports back through Qt signals. The networking analogy: the main thread is the control plane that must stay responsive; workers are the data plane doing the heavy forwarding. `engine.py`, `planner.py`, `verify.py` and `pkce.py` are pure functions with no I/O, so most tests need neither Qt nor a network.

## Sign-in flow mapped to modules (built in M2)

1. `ui/tray.py`: user clicks Sign in; `ui/account.py` starts `auth/sign_in.py` on a worker thread.
2. `auth/pkce.py`: creates `code_verifier`, `code_challenge` (S256) and `state`.
3. `auth/loopback.py`: listens on `127.0.0.1` only, on the port from `SPOTIFY_REDIRECT_URI`.
4. `auth/oauth.py`: opens the browser at `accounts.spotify.com/authorize` with the four playlist scopes, `user-read-private` and the two playback scopes.
5. `auth/loopback.py`: accepts one callback, checks `state`, shows "You can close this tab", stops.
6. `auth/oauth.py`: exchanges `code` plus `code_verifier` for tokens.
7. `auth/token_store.py`: refresh token to Credential Manager; access token stays in memory.
8. `auth/oauth.py` (`SpotifyAuth`): on 401 refresh once and retry; on `400 invalid_grant` read the saved token again: if another FairShuffle process saved a newer one, try that once; delete the saved token only while it is still the one Spotify refused (#107), then raise `SignInRequired`. `spotify/client.py` sends every API call through it.

Scopes are the four playlist scopes, `playlist-read-private`, `playlist-read-collaborative`, `playlist-modify-private` and `playlist-modify-public`, plus `user-read-private`. Spotify's scopes page lists `user-read-private` as the scope `GET /me` needs, and the docs don't say whether `display_name` comes back without it, so Derek chose to ask for it (P2-4). Its other fields (country, product, explicit content) are gone for development mode apps, so it adds nothing else. `user-read-email` is not asked for. If Spotify gives no name, the menu falls back to "Signed in to Spotify".

The true shuffle player (M6) adds `user-read-playback-state` (read what is playing and on which device) and `user-modify-playback-state` (play, pause, skip and set Spotify's shuffle). `SpotifyAuth.can_control_playback` compares them with the scopes Spotify lists in its token reply. A reply that lists no scopes is taken on trust, so nobody is sent back to the browser for nothing; the player then hears about a missing scope from Spotify's 403.

## Shuffle flow mapped to modules (built in M4 and M5)

1. `ui/picker.py`: user picks a playlist and presses Shuffle; `ui/shuffle.py` starts the run on a worker thread.
2. `spotify/cache.py` and `spotify/playlists.py`: reads all items in pages of 50, or reuses them when the playlist's `snapshot_id` is unchanged. The items call itself carries no `snapshot_id`, so the shuffle compares it from `GET /playlists/{id}` before and after reading (P4-06).
3. `storage/backups.py`: writes the current order to `%APPDATA%\FairShuffle\backups\`.
4. `shuffle/engine.py` then `shuffle/planner.py`: random order, then the move list (D12).
5. `shuffle/runner.py`: applies the writes through `spotify/client.py`; progress goes to the picker's status line and Cancel through `ui/shuffle.py`.
6. `shuffle/verify.py`: re-reads and compares item counts and URIs.
7. `ui/tray.py`: "Shuffled Road Trip. Play it from track 1 with Spotify's shuffle off. If the old order shows, sort the playlist by Custom order."

## True Shuffle flow mapped to modules (built in M6)

FairShuffle acts as a remote control: the Spotify app plays the audio, and FairShuffle sends it commands through the Web API Player endpoints (Premium only). In networking terms, FairShuffle builds the route once and installs it, and the Spotify app forwards along it on its own.

1. `ui/tray.py`: the user ticks **True Shuffle**. `ui/true_shuffle.py` checks that the sign-in has the playback scopes, then starts the session on a worker thread.
2. `spotify/player.py`: `controllable_device()` finds the active Spotify app (or stops with "Open the Spotify app…" before anything changes), then `GET /me/player` says which playlist is playing and which song.
3. `spotify/playlists.py`: reads that playlist's items. It must be one the user owns or collaborates on (Spotify's February 2026 rule).
4. `shuffle/session.py` with `shuffle/engine.py`: the rest of the playlist, without the song on now, in a Fisher-Yates order. Local files are left out, and the list is capped at `MAX_SONGS` with a fair sample. Spotify's shuffle goes off; the song on now plays on untouched.
5. `ui/true_shuffle.py`: the tick box shows on, and a notice gives the song count. Every 5 s it reads `GET /me/player` and `look()` says what is on. While the song plays out, a one-shot timer is set for 4 s before its end (paused, no timer).
6. `shuffle/session.py` `hand_over()`: reads the player once more, waits on its worker until 0.3 s before the song ends, then `PUT /me/player/play` with the `uris` list (P6-01a). Nothing is written to any playlist or library. It reads the state back and sends the play again until Spotify reports our first song on, since Spotify says the order of player commands is not guaranteed. Like a make-before-break cutover, the old path carries the music until the new one takes over at a clean boundary.
7. While on: a song that came on before the hand over (the user pressed Next) plays out in its place (`adopt()`); a playlist the user starts in Spotify gets a fresh order from step 2 (V1-6); anything else leaves True Shuffle on and waiting.
8. Untick: `shuffle/session.py` `stop()` restores Spotify's shuffle setting. After the hand over it also plays the original playlist from the song that is on now, at the same point. If the user had already moved on, it changes nothing.

## Where data lives

| Data | Location | In Git? | Built in |
|------|----------|---------|----------|
| Spotify Client ID (development) | `.env` in the project folder | Never | M2 |
| Spotify Client ID (prototype .exe) | `.env` next to `FairShuffle.exe`, copied in by the user (P5-4) | Never; the build refuses to ship one | M5 |
| Refresh token | Windows Credential Manager, service `FairShuffle` | Never | M2 |
| Access token | Memory only | Never | M2 |
| Settings (no secrets) | `%APPDATA%\FairShuffle\settings.json` | No | M5 |
| Playlist backups | `%APPDATA%\FairShuffle\backups\` | No | M4 |
| Logs (secrets and home folder redacted) | `%LOCALAPPDATA%\FairShuffle\logs\` | No | M1 |

## Toolchain (D18 to D24 as answered)

| Tool | Version on 2026-10-20 (from `uv.lock` and the hook revs, except Python and uv) | Used for |
|------|----------------------------|----------|
| Python | 3.14 (`.python-version`; 3.14.8 locally) | the app |
| uv | 0.13.1 (installed in P0-3) | Python install, venv, dependencies, lockfile |
| PySide6-Essentials | 6.12.1 | tray, windows, local socket |
| ruff | 0.17.7 (P0-24) | format and lint, including the `S` security rules |
| pyright | 1.1.414 (with bundled Node) | type checking, same engine as the pyright-lsp plugin |
| pytest, pytest-qt, pytest-cov | 9.2.0, 4.5.0, 7.1.0 | tests and coverage |
| pre-commit | 4.7.0 | runs gitleaks, ruff and hygiene hooks before every commit |
| gitleaks | 8.30.1 | pre-commit hook and CI secret scan |
| PyInstaller | 6.22.3 (D25, in the `build` dependency group) | `scripts/build_exe.py` builds `dist/FairShuffle/` from `packaging/fairshuffle.spec` |
| Inno Setup | 6 (on GitHub's Windows runners; `winget install JRSoftware.InnoSetup` locally) | `scripts/build_exe.py --installer` wraps the folder in the per-user installer from `packaging/fairshuffle.iss` (D15 C, P9-1) |
| Pillow | 13.0 (`docs` group) | writes the README demo GIF in `scripts/make_screenshots.py` (P8-5) |

A sample project with the proposed `pyproject.toml` resolved and locked cleanly with uv on Python 3.14.8, and ruff and pyright ran clean on it.
