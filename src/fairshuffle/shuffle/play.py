"""Plays a playlist from the picker's Play button (V1-19), starting Spotify first if it has to.

play_playlist() runs on a worker thread, in this order:

1. With True Shuffle on, read the playlist and deal its fair order (session.deal_fresh()), so a
   playlist that can't be played is found out before anything is started.
2. Find where to play: the device Spotify is active on, else the Spotify app on this PC. If that
   isn't running it is started in the background (spotify/desktop.py) and given up to
   CONNECT_SECONDS to sign in to Spotify Connect. The networking picture: the app has to join the
   network and register before a controller can send it anything.
3. Play: the fair order from its first song, or the playlist from track 1 with Spotify's shuffle
   off, so a playlist shuffled by FairShuffle plays as written.

A device can be listed a moment before it takes commands, and one that has just quit can still be
listed, so "no such device" is tried again a few times. As everywhere, Spotify doesn't promise the
order of player commands, so the state is read back after them.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from fairshuffle.shuffle import session as true_shuffle
from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient
from fairshuffle.spotify.desktop import is_this_pc
from fairshuffle.spotify.errors import DeviceRestricted, NoActiveDevice, SpotifyError

CONNECT_SECONDS = 45  # a cold start of Spotify on a slow PC, sign-in included
LISTED_SECONDS = 8  # an app that is open already but not listed yet, as when just opened
DEVICE_CHECK_SECONDS = 1.0  # between reads of the device list while waiting for the app
TUCK_SECONDS = 0.25  # how often a Spotify we started is checked for a window to hide
PLAY_TRIES = 6  # a device that isn't ready yet
PLAY_RETRY_SECONDS = 1.0
# The read-backs after a play on a Spotify that has only just started: it takes longer to report,
# and playing again too early would restart the song.
FRESH_START_WAITS = (2.0, 2.0, 3.0)

NOT_CONNECTED = (
    "Spotify started but didn't connect. Open it from the taskbar, check that you're signed in, "
    "then press Play again."
)
NOT_READY = "Spotify is open but isn't ready to play. Wait a moment, then press Play again."

log = logging.getLogger(__name__)


class PlayCancelled(SpotifyError):
    """FairShuffle is quitting or the user signed out. sleep raises it to stop the wait."""


class SpotifyApp(Protocol):
    """The calls made on the Spotify app on this PC (desktop.DesktopApp), so tests can fake it."""

    def running(self) -> bool: ...
    def start(self) -> None: ...
    def tuck_away(self) -> bool: ...
    def bring_back(self) -> None: ...


@dataclass(frozen=True)
class Played:
    """What Play did. session is set when it plays in a True Shuffle order."""

    started_spotify: bool
    session: true_shuffle.Session | None = field(default=None, repr=False)


def play_playlist(
    client: SpotifyClient,
    playlist_id: str,
    app: SpotifyApp,
    *,
    fair: bool,
    previous: true_shuffle.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Played:
    """Play the playlist now: in a fair random order when fair, else as it is written. Raises a
    SpotifyError with a message for the user when it can't. sleep may raise PlayCancelled to stop
    early."""
    played = False
    try:
        dealt = true_shuffle.deal_fresh(client, playlist_id, previous=previous) if fair else None
        here = app.running()
        device = _active_device(client, here)
        started = device is None and not here
        waits: Sequence[float] = true_shuffle.CHECK_WAITS
        if started:
            app.start()
            sleep = _tucking(app, sleep)
            waits = FRESH_START_WAITS
        if device is None:
            device = (
                _wait_for_device(client, sleep, CONNECT_SECONDS, NOT_CONNECTED)
                if started
                else _this_pc(player.devices(client))
                or _wait_for_device(client, sleep, LISTED_SECONDS, NOT_READY)
            )
        target = device

        def play() -> true_shuffle.Session | None:
            if dealt is None:
                play_in_order(client, playlist_id, target.id, sleep, waits)
                return None
            return true_shuffle.play_fresh(
                client,
                dealt,
                target.id,
                sleep,
                keep_shuffle_record=previous is not None,
                waits=waits,
            )

        session = _once_ready(play, sleep)
        played = True
    finally:
        if not played:  # never leave a hidden Spotify out of reach, whichever Play hid it
            app.bring_back()
    return Played(started, session)


def play_in_order(
    client: SpotifyClient,
    playlist_id: str,
    device_id: str | None,
    sleep: Callable[[float], None] = time.sleep,
    waits: Sequence[float] = true_shuffle.CHECK_WAITS,
) -> bool:
    """Play the playlist from track 1 with Spotify's shuffle off. True once Spotify reports it."""

    def play() -> None:
        uri = f"spotify:playlist:{playlist_id}"
        player.play(client, context_uri=uri, offset=0, device_id=device_id)

    true_shuffle.shuffle_off(client, player.playback_state(client), device_id)
    play()
    for check in range(true_shuffle.CHECKS):
        sleep(waits[min(check, len(waits) - 1)])
        state = player.playback_state(client)
        on = state is not None and (state.context_uri or "").endswith(f":{playlist_id}")
        if on and state is not None and not state.shuffle:
            log.info("Played a playlist from track 1")
            return True
        if check == true_shuffle.CHECKS - 1:
            break
        if on:  # playing track 1 already; only what comes after it was still shuffled
            player.set_shuffle(client, False, device_id)
        else:
            play()
    log.warning("Spotify didn't confirm the playlist in time")
    return False


def _active_device(client: SpotifyClient, here: bool) -> player.Device | None:
    """The device Spotify is active on, if any. here says whether Spotify runs on this PC: Spotify
    can still list the app on this PC, even as active, for a while after it has quit."""
    active = next((device for device in player.devices(client) if device.is_active), None)
    if active is None or (not here and is_this_pc(active)):
        return None
    if active.is_restricted:
        raise DeviceRestricted(player.RESTRICTED)
    return active


def _wait_for_device(
    client: SpotifyClient, sleep: Callable[[float], None], seconds: int, message: str
) -> player.Device:
    """The Spotify app on this PC, once Spotify lists it. NoActiveDevice with message if it
    doesn't in time."""
    for _ in range(round(seconds / DEVICE_CHECK_SECONDS)):
        sleep(DEVICE_CHECK_SECONDS)
        device = _this_pc(player.devices(client))
        if device is not None:
            return device
    log.warning("The Spotify app on this PC never showed up as a device")
    raise NoActiveDevice(message)


def _this_pc(devices: Sequence[player.Device]) -> player.Device | None:
    """The Spotify app on this PC. Never another computer, even when it is the only one listed:
    music starting on a PC in another room (or at work) would be worse than a message."""
    usable = [device for device in devices if device.id is not None and not device.is_restricted]
    return next((device for device in usable if is_this_pc(device)), None)


def _once_ready[T](play: Callable[[], T], sleep: Callable[[float], None]) -> T:
    """Run play, again after a moment while Spotify says there is no such device."""
    for _ in range(PLAY_TRIES - 1):
        try:
            return play()
        except NoActiveDevice:
            sleep(PLAY_RETRY_SECONDS)
    try:
        return play()
    except NoActiveDevice:
        raise NoActiveDevice(NOT_READY) from None


def _tucking(app: SpotifyApp, sleep: Callable[[float], None]) -> Callable[[float], None]:
    """sleep in short steps, hiding any window the Spotify we started opens meanwhile."""

    def tucking_sleep(seconds: float) -> None:
        for _ in range(max(1, round(seconds / TUCK_SECONDS))):
            sleep(TUCK_SECONDS)
            app.tuck_away()

    return tucking_sleep
