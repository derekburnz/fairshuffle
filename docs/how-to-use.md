# How to use FairShuffle

Everything the app does, in more detail than the [README](../README.md). To connect it to Spotify the first time, see [Setting up your Spotify developer app](spotify-setup.md).

## Install, portable copy and uninstall

The installer works for your Windows account only: no admin rights, a Start menu shortcut (a desktop one if you tick it) and an uninstaller in Settings > Apps. FairShuffle then lives in the notification area, the hidden icons flyout behind `^` on the taskbar. Drag the die icon onto the taskbar to keep it in view.

Prefer not to install? Each [release](https://github.com/derekburnz/fairshuffle/releases/latest) also has a portable zip: unzip it anywhere you can write to and run `FairShuffle.exe`. Every versioned download has a `.sha256` checksum file next to it if you want to check it (`Get-FileHash <file>`).

To remove FairShuffle, uninstall it from Settings > Apps. The [privacy note](../PRIVACY.md) lists the few files it leaves behind and how to remove them.

## Sign in

Right-click the icon and pick **Sign in to Spotify**. Your browser opens Spotify's sign-in page; approve FairShuffle and close the tab when it says you're done. The menu then reads "Signed in as" with your Spotify name. FairShuffle stays signed in across restarts until you pick **Sign out** or six months pass, after which it asks you to sign in again.

## True Shuffle (play in a fair order without changing the playlist)

True Shuffle needs Spotify Premium, because Spotify only lets apps control playback for Premium accounts.

1. **The first time only:** if you signed in with v0.5.0 or older, pick **Allow playback control** in the tray menu and approve FairShuffle in the browser once more. It asks for two more permissions: seeing what is playing and controlling playback.
2. In the Spotify app (on this PC or any device), play one of your playlists as usual. It must be one you made or collaborate on, because Spotify only lets apps read the songs of those.
3. Right-click the FairShuffle icon and tick **True Shuffle**, or turn on the **True Shuffle** switch at the top of the picker. The two are the same switch, and the picker's says **On** or **Off** beside it. The song that is playing carries on untouched, and Spotify's Up next turns to a fair random order straight away: FairShuffle puts the next 10 songs of the order in Spotify's queue and adds the next one each time a song comes on. Spotify's shuffle turns off. A notice says how many songs are in the order.
4. Go back to Spotify and listen. Next plays the next song of the fair order at once. Keep FairShuffle running in the tray while you listen, since it tops up Spotify's queue as you go. When the whole order has played, the playlist starts a fresh fair round.
5. While True Shuffle is on, start any other playlist of yours in Spotify: FairShuffle notices within a few seconds and deals that playlist a fresh fair order, after the song you started. The fair songs still queued from the last playlist may play first, since Spotify doesn't let apps take them out; press **Clear queue** in Spotify to skip them. Albums, Liked Songs and podcasts play as usual, and True Shuffle waits for your next playlist.
6. To go back to normal, untick **True Shuffle** (or turn the picker's switch off). Spotify's shuffle goes back to how you had it, and the playlist carries on from the song that is playing.

Spotify gives apps no way to take songs out of its queue, so the songs FairShuffle queued (usually 10) stay there after you turn True Shuffle off, and Spotify may play them before your next playlist. To get rid of them, open the queue in Spotify and press **Clear queue**. If you clear the queue while True Shuffle is on, FairShuffle fills it again with the rest of the fair order.

The order goes to Spotify through its queue, so nothing is added to your library and the playlist itself is not changed. Local files can't be played this way, so they are left out, and the notice says how many. A very long playlist plays a fair random pick of 1,000 songs, and the next round is a fresh pick. If you pick another song of the playlist yourself, it plays out and the fair songs in the queue follow it, so a song is never cut off.

## Shuffle a playlist

1. Left-click the icon, or pick **Shuffle a playlist** in its menu. The picker lists every playlist you own or collaborate on, each with its Spotify cover picture and item count. Playlists you only follow can't be reordered, so they aren't listed.
2. Pick a playlist. Type in the search box to narrow a long list.
3. Choose how to write the new order, with **Keep date added when shuffling** in **Settings**:
   - **Fast (unticked, the default):** rewrites the list in a few seconds. Every song's "date added" becomes now, and local files can't be written back, so FairShuffle asks first if the playlist has any.
   - **Keep date added (slower), ticked:** moves the songs one at a time, so dates and local files stay as they were. About 20 seconds for 60 songs. FairShuffle remembers the choice.
4. Press **Shuffle**. The line under the list shows progress; **Cancel** stops a keep-order shuffle between moves, or a fast one before it starts writing.
5. When it's done, a notice says "Shuffled" with the playlist's name.

Before every shuffle FairShuffle saves the current order to `%APPDATA%\FairShuffle\backups`, and afterwards it reads the playlist back to check every song is still there in the new order.

![The picker shuffling Road Trip, 31 of 59 steps, about 10 seconds left](screenshots/picker-progress.png)

## Play it

Open the playlist in Spotify (the picker's **Open in Spotify** button opens whichever playlist is selected), **turn Spotify's shuffle off** and start from **track 1**. If the songs still show in the old order, set the playlist's sort to **Custom order**. The new order is saved in the playlist itself, so it plays the same on your phone, your PC and any speaker.

## Undo

Pick the playlist and press **Undo** to put back the order from before its last shuffle. Undo is greyed out for a playlist FairShuffle has no backup of. If songs were added since the shuffle, or the playlist has local files, a fast Undo asks before removing them and offers keep-order mode instead, and if a shuffle stops partway (a lost connection, the PC going to sleep or the playlist being edited somewhere else), FairShuffle stops, checks the playlist and offers Undo straight away. Nothing is ever lost on the way: a partly shuffled playlist still holds every song.

## Play a playlist without opening Spotify

Press the round **Play** button beside a playlist in the picker, or select it and press Enter. The sound comes from the Spotify app, so if Spotify isn't running FairShuffle starts it in the background, with its window kept off the taskbar; that takes a few seconds. If Spotify is already playing on another device, such as your phone, the playlist plays there.

With **True Shuffle** off, the playlist plays from track 1 with Spotify's shuffle off, so a playlist you shuffled plays exactly as written. With it on, the playlist plays in a fresh fair random order from the very first song. To see Spotify's window again, press **Open in Spotify**. Play needs Spotify Premium.

## Now playing

The picker's right side shows what Spotify is playing: the cover, title, artist and time, with **Previous**, **Play** or **Pause** and **Next** buttons, a volume slider and the songs up next. It follows whatever Spotify plays on any of your devices, True Shuffle included.

![The picker with the now playing panel: Midnight Avenue by Nova Reyes, 1:24 of 3:41, a volume slider under the buttons and four songs up next](screenshots/now-playing.png)

The **Now playing** button by "Your playlists" hides or shows the panel, and FairShuffle remembers which. The buttons and the slider need Spotify Premium, and the panel asks Spotify what is playing only while it is on screen. Click the Spotify logo under it to open the song in Spotify.

The slider under the buttons sets Spotify's own volume on the device that is playing, not the Windows volume. Drag it, click anywhere on its track or use the arrow keys. It is greyed when that device keeps its own volume, as phones and some speakers do.

## Settings

![The Settings window with Theme, Start with Windows, Keep date added and Check for updates automatically](screenshots/settings-window.png)

When you start FairShuffle yourself, from the Start menu, a desktop icon or the installer's last page, it opens the playlist picker as soon as your sign-in is ready; starting it again while it runs brings the picker back. Closing the picker leaves FairShuffle in the tray.

Pick **Settings** in the tray menu. **Theme** makes FairShuffle's windows light, dark or the same as Windows (the default); the sun or moon button at the top of the picker switches between light and dark in one click. **Start FairShuffle when I sign in to Windows** puts FairShuffle quietly in the tray each time you sign in, without opening the picker (off by default; only the built FairShuffle.exe can do this, and Windows' own Settings > Apps > Startup page shows the same switch). **Keep date added when shuffling** picks the slower keep-order mode for **Shuffle**. **Check for updates automatically** (on by default) lets FairShuffle look for a new version when you open it and once a day, and tell you when one is out. Changes apply at once.

## Updates

Pick **Check for updates** in the tray menu, or press it in the picker's button row, at any time. When a newer FairShuffle is out, **Update now** downloads the installer from the GitHub release, checks its SHA-256 checksum, closes FairShuffle, installs the new version over the old one and opens it again; your sign-in and settings stay. FairShuffle also looks by itself each time you open it. While a newer version is out, a banner at the top of the picker says so and the button in the row turns into **Get update**, which opens the same window; when the picker is closed, a check in the background shows a notification you can click instead. A portable zip copy, or a run from source, can't update itself and gets **Open download page** instead. FairShuffle 1.0.1 and older don't have the button, so install the first version that does by hand once.

![The update window: FairShuffle 1.1.0 is available, with What's new, Update now and Close](screenshots/update-window.png)

## If something goes wrong

- **"Not connected to a Spotify app yet"**: no Client ID is saved; pick **Set up FairShuffle** in the tray menu.
- **The sign-in page says the redirect URI is invalid**: the Redirect URI in your Spotify app must be exactly the one the setup window shows, `http://127.0.0.1:8888/callback`.
- **The sign-in page complains about the client**: the Client ID is wrong; enter it again with **Change Spotify app** in Settings.
- **True Shuffle says "Open the Spotify app…"**: Spotify only takes commands for a device that is active, so open Spotify and press play first.
- **True Shuffle says it takes over when you play one of your playlists**: it works on playlists you made or collaborate on, not on albums, Liked Songs, podcasts or other people's playlists. It stays on and takes over at your next playlist.
- **Play says Spotify started but didn't connect**: open Spotify from the taskbar and check that you are signed in there with the same account, then press Play again.
- **True Shuffle says Premium is needed**: playback control is a Premium feature of Spotify's Web API, for every user.
- **Windows blocks FairShuffle**: it isn't code signed yet, so SmartScreen asks first (**More info**, **Run anyway**). Smart App Control blocks unsigned apps outright and has no per-app exception, so the installer and **Update now** stop with a Smart App Control message. Turn it off in Windows Security > App & browser control, install or update, then turn it back on. [Microsoft says](https://support.microsoft.com/en-us/topic/what-is-smart-app-control-285ea03d-fa88-4d56-882e-6698afdb7003) recent Windows updates allow that without reinstalling Windows, but not on every PC (for example with optional diagnostic data off), so check that before you turn it off. The installed FairShuffle keeps running with Smart App Control back on; only a new installer is blocked. Building it yourself (see [Building FairShuffle.exe](development.md#building-fairshuffleexe)) also works.
- **Anything else**: the log is in `%LOCALAPPDATA%\FairShuffle\logs\fairshuffle.log`. Tokens, codes and your home folder are masked before anything is written there.
