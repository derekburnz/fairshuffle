"""Live check for the Play button (V1-19) against the real Spotify app, on "Shuffle Test" only.

Dev only, run by hand on Derek's PC. It never writes to a playlist and never closes a Spotify that
is open. Spotify plays sound on that PC for about a minute. Steps, each printed with PASS or FAIL:

1. With Spotify closed (skipped when it is open): Play starts it in the background. It must not
   take the focus or show a window on screen, and must end up off the taskbar.
2. "Shuffle Test" plays from track 1 with Spotify's shuffle off.
3. With True Shuffle on, Play deals a fair order and plays it from its first song.
4. Bringing Spotify back puts its window on the taskbar again.

At the end playback is paused, Spotify's own shuffle is off and Spotify is left open. Prints counts, timings and the app's own
messages only: no song names, URIs, IDs or device names.

Before running: signed in to FairShuffle with playback control, then FairShuffle quit from its
tray menu (the script takes the app's lock) and, for step 1, Spotify closed.

    uv run python scripts/live_play_check.py
"""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Callable

from live_true_shuffle_check import (
    MAX_TEST_SONGS,
    Report,
    Stop,
    find_test_playlist,
    hold_app_lock,
)

from fairshuffle.app import start_logging
from fairshuffle.auth.oauth import SignInRequired, SpotifyAuth, TokenError
from fairshuffle.auth.token_store import TokenStoreError
from fairshuffle.config import ConfigError, load_settings
from fairshuffle.shuffle.planner import writable_uris
from fairshuffle.shuffle.play import play_playlist
from fairshuffle.spotify import desktop, player
from fairshuffle.spotify.client import SpotifyClient, new_session
from fairshuffle.spotify.errors import SpotifyError
from fairshuffle.spotify.playlists import list_editable_playlists, read_playlist_items
from fairshuffle.spotify.profile import user_id

SAMPLE_SECONDS = 0.1


class Watcher:
    """Samples Spotify's windows while Play works: on screen, on the taskbar, in focus."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.on_screen = 0
        self.on_taskbar = 0
        self.focused = 0
        self.samples = 0
        self.first_window: float | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        while not self._stop.wait(SAMPLE_SECONDS):
            spotify = desktop._processes(desktop.EXE)
            hidden = set(desktop._windows(spotify, hidden_only=True))
            shown = set(desktop._windows(spotify)) - hidden
            minimized = set(desktop._windows(spotify, minimized_only=True))
            if shown and self.first_window is None:
                self.first_window = time.monotonic() - self.started
            self.on_screen += bool(shown - minimized)
            self.on_taskbar += bool(minimized)
            self.focused += _foreground_process() in spotify
            self.samples += 1

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()


def _foreground_process() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(process))
    return process.value


def shown_windows() -> set[int]:
    spotify = desktop._processes(desktop.EXE)
    return set(desktop._windows(spotify)) - set(desktop._windows(spotify, hidden_only=True))


def state_when(
    client: SpotifyClient, ready: Callable[[player.PlaybackState], bool]
) -> player.PlaybackState | None:
    """The player state once ready says so, or the last one read after about 6 s."""
    state = None
    for _ in range(6):
        state = player.playback_state(client)
        if state is not None and ready(state):
            break
        time.sleep(1)
    return state


def live_check(client: SpotifyClient, playlist_id: str, app: desktop.DesktopApp) -> Report:
    report = Report()
    songs = writable_uris(read_playlist_items(client, playlist_id))

    cold = not app.running()
    watcher = Watcher()
    began = time.monotonic()
    played = play_playlist(client, playlist_id, app, fair=False)
    took = time.monotonic() - began
    time.sleep(3)  # a window that turns up late counts too
    watcher.stop()
    if cold:
        window = watcher.first_window
        seen = f"first window after {window:.1f} s" if window is not None else "no window seen"
        report.check("1 the windows were watched", watcher.samples > 20, f"{watcher.samples} times")
        report.check("1 Play started Spotify", played.started_spotify, f"{took:.1f} s, {seen}")
        report.check("1 never on screen", watcher.on_screen == 0, f"{watcher.on_screen} samples")
        report.check("1 never took the focus", watcher.focused == 0, f"{watcher.focused} samples")
        report.check(
            "1 off the taskbar at the end",
            not shown_windows(),
            f"on it for {watcher.on_taskbar} samples of {SAMPLE_SECONDS} s",
        )
    else:
        report.note("1 skipped: Spotify was open already")
        report.check("1 an open Spotify isn't started again", not played.started_spotify)

    state = state_when(client, lambda now: now.is_playing)
    song = state.item.uri if state is not None and state.item is not None else None
    context = state.context_uri if state is not None else None
    report.check("2 the playlist plays", (context or "").endswith(f":{playlist_id}"))
    report.check("2 from track 1", bool(songs) and song == songs[0])
    report.check("2 with Spotify's shuffle off", state is not None and not state.shuffle)
    listed = [device for device in player.devices(client) if desktop.is_this_pc(device)]
    report.check("2 Spotify names this PC after itself", len(listed) == 1, f"{len(listed)} match")

    fair = play_playlist(client, playlist_id, app, fair=True).session
    state = state_when(client, lambda now: now.is_playing and now.context_uri is None)
    song = state.item.uri if state is not None and state.item is not None else None
    report.check("3 a fair order was dealt", fair is not None and len(fair.order) == len(songs))
    report.check("3 it plays from its first song", fair is not None and song == fair.order[0])
    report.check("3 Spotify confirmed it", fair is not None and fair.confirmed)

    if cold:
        report.check("4 still off the taskbar", not shown_windows())
        app.bring_back()
        time.sleep(1)
        report.check("4 back on the taskbar when asked", bool(shown_windows()))
    return report


def main() -> int:
    try:
        lock = hold_app_lock()
    except Stop as error:
        print(f"Stopped: {error}")
        return 2
    try:
        start_logging()  # after the lock: the tray app shares this log file, same redaction
        with new_session() as http:
            auth = SpotifyAuth.from_store(http, load_settings())
            if auth is None or not auth.can_control_playback:
                raise Stop("Sign in from the FairShuffle tray and allow playback, then quit it.")
            client = SpotifyClient(auth)
            owner = user_id(client)
            if owner is None:
                raise Stop("Spotify didn't say who is signed in.")
            playlist = find_test_playlist(list_editable_playlists(client, owner), owner)
            if playlist.item_count is not None and playlist.item_count > MAX_TEST_SONGS:
                raise Stop(f"More than {MAX_TEST_SONGS} songs: is this really the test one?")
            app = desktop.DesktopApp()
            try:
                report = live_check(client, playlist.id, app)
            finally:  # also after an error or Ctrl+C: never leave it playing out of sight
                app.bring_back()
                with contextlib.suppress(SpotifyError):  # already paused, say
                    player.pause(client)
        print("\nSummary:")
        for name, passed in report.results:
            print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        return 0 if report.passed else 1
    except (ConfigError, Stop, SignInRequired, SpotifyError, TokenError, TokenStoreError) as error:
        print(f"Stopped: {error}")
        return 2
    except KeyboardInterrupt:
        print("Stopped: interrupted.")
        return 2
    except Exception as error:  # noqa: BLE001  # a bug of ours: the class only, as the app does
        print(f"Stopped: unexpected {type(error).__name__}.")
        return 2
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
