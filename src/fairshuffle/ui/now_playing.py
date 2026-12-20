"""What the Spotify app is playing, with pause, next and previous, for the now playing panel.

FairShuffle still plays no audio: like a network management station polling a switch over SNMP,
it reads the Spotify app's state every few seconds and sends it commands. The reads run only
while the panel is on screen (watch(True)), so a hidden panel costs nothing.

Each look reads GET /me/player (the song, its cover, play or pause, how far in). The queue (GET
/me/player/queue) changes far less often, so it is read again only when the song changes, after
one of our commands, or every QUEUE_EVERY looks for songs added in Spotify meanwhile.

Spotify's player pages say the order of execution is not guaranteed across Player calls, so
after a command the panel looks again a moment later (SETTLE_MS) rather than guessing the result.
Like the other controllers, anything that talks to Spotify runs on Qt's thread pool and reports
back through a signal, and a generation number drops a result that arrives after a sign-out.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient
from fairshuffle.spotify.errors import SignInRequired, SpotifyError
from fairshuffle.ui.account import (
    UNEXPECTED,
    AccountController,
    AccountState,
    AccountStatus,
    run_in_thread_pool,
)

# How often to look while the panel is on screen: quick enough that a skip in the Spotify app
# shows within a couple of seconds, at one small read each time.
POLL_MS = 2_000
QUEUE_EVERY = 8  # looks between queue reads when nothing else asks for one (about 16 s)
SETTLE_MS = 400  # the look after a command waits this long for Spotify to carry it out

NOT_SIGNED_IN = "Sign in to Spotify from the tray menu to see what's playing."
NEEDS_PLAYBACK_SIGN_IN = 'Pick "Allow playback control" in the tray menu to see what\'s playing.'
NOTHING_PLAYING = "Nothing is playing. Play something in the Spotify app."
SIGN_IN_AGAIN = "Spotify needs you to sign in again."

log = logging.getLogger(__name__)

Runner = Callable[[Callable[[], Any], Callable[[Any], None]], None]


class PanelState(Enum):
    NOT_SIGNED_IN = auto()
    NEEDS_PLAYBACK_SIGN_IN = auto()
    NOTHING_PLAYING = auto()
    PLAYING = auto()  # a song is loaded, playing or paused (is_playing says which)


@dataclass(frozen=True)
class PanelStatus:
    state: PanelState
    song: player.NowPlaying | None = field(default=None, repr=False)
    is_playing: bool = False
    progress_ms: int | None = None
    upcoming: tuple[player.NowPlaying, ...] = field(default=(), repr=False)
    message: str | None = field(default=None, repr=False)  # the last command's failure, if any
    busy: bool = False  # a command is under way; the buttons wait for it


class Command(Enum):
    PLAY_PAUSE = auto()
    NEXT = auto()
    PREVIOUS = auto()


@dataclass(frozen=True)
class _Seen:
    state: player.PlaybackState | None
    queue: tuple[player.NowPlaying, ...] | None  # None: not read this time, keep the last one


@dataclass(frozen=True)
class _Failed:
    message: str


class NowPlayingController(QObject):
    """Reads what Spotify plays while the panel watches, and sends its button presses."""

    status_changed = Signal(object)  # a PanelStatus

    def __init__(
        self,
        account: AccountController,
        runner: Runner = run_in_thread_pool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._account = account
        self._run = runner
        self._status = PanelStatus(PanelState.NOTHING_PLAYING)
        self._generation = 0
        self._looking = False
        self._looks = 0
        self._want_queue = True
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_MS)
        self.poll_timer.timeout.connect(self.look)
        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True)
        self.settle_timer.setInterval(SETTLE_MS)
        self.settle_timer.timeout.connect(self.look)
        account.status_changed.connect(self._on_account_status)
        self._set(self._signed_out_status() or self._status)

    @property
    def status(self) -> PanelStatus:
        return self._status

    @property
    def watching(self) -> bool:
        return self.poll_timer.isActive()

    def watch(self, on: bool) -> None:
        """Start looking (the panel came on screen) or stop (it was hidden or closed)."""
        if on and not self.poll_timer.isActive():
            self._want_queue = True
            self.poll_timer.start()
            self.look()
        elif not on:
            self.poll_timer.stop()
            self.settle_timer.stop()

    def look(self) -> None:
        """Read Spotify's player now. Skipped while a look or a command is under way."""
        client = self._ready_client()
        if client is None or self._looking or self._status.busy:
            return
        self._looking = True
        self._looks += 1
        with_queue = self._want_queue or self._looks % QUEUE_EVERY == 0
        self._want_queue = False
        generation = self._generation
        self._run(lambda: _look(client, with_queue), lambda seen: self._seen(generation, seen))

    def press(self, command: Command) -> None:
        """A button in the panel. Ignored while another command is under way or nothing plays."""
        client = self._ready_client()
        status = self._status
        if client is None or status.busy or status.state is not PanelState.PLAYING:
            return
        playing = status.is_playing
        generation = self._generation
        self._set(_replace(status, busy=True, message=None))
        self._run(
            lambda: _send(client, command, playing),
            lambda result: self._sent(generation, result),
        )

    # Results ------------------------------------------------------------------------------------

    def _seen(self, generation: int, seen: object) -> None:
        if generation != self._generation:
            return
        self._looking = False
        if isinstance(seen, _Failed):
            if seen.message == SIGN_IN_AGAIN:
                self._set(_replace(self._status, message=seen.message))
            return  # a failed look changes nothing; the next one tries again
        if not isinstance(seen, _Seen):
            return
        state = seen.state
        if state is None or state.item is None:
            self._want_queue = True
            self._set(PanelStatus(PanelState.NOTHING_PLAYING, message=NOTHING_PLAYING))
            return
        previous = self._status.song
        if previous is None or previous.uri != state.item.uri:
            self._want_queue = seen.queue is None  # the song changed: read the queue next time
        upcoming = seen.queue if seen.queue is not None else self._status.upcoming
        self._set(
            PanelStatus(
                PanelState.PLAYING,
                song=state.item,
                is_playing=state.is_playing,
                progress_ms=state.progress_ms,
                upcoming=upcoming,
                message=self._status.message,
            )
        )

    def _sent(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        message = result.message if isinstance(result, _Failed) else None
        self._set(_replace(self._status, busy=False, message=message))
        self._want_queue = True
        self.settle_timer.start()

    # Sign-in --------------------------------------------------------------------------------------

    def _ready_client(self) -> SpotifyClient | None:
        client = self._account.client
        account = self._account.status
        if client is None or account.state is not AccountState.SIGNED_IN or not account.playback:
            return None
        return client

    def _signed_out_status(self) -> PanelStatus | None:
        account = self._account.status
        if self._account.client is None or account.state is not AccountState.SIGNED_IN:
            return PanelStatus(PanelState.NOT_SIGNED_IN, message=NOT_SIGNED_IN)
        if not account.playback:
            return PanelStatus(PanelState.NEEDS_PLAYBACK_SIGN_IN, message=NEEDS_PLAYBACK_SIGN_IN)
        return None

    def _on_account_status(self, _status: AccountStatus) -> None:
        self._generation += 1  # anything under way belongs to the old sign-in
        self._looking = False
        self.settle_timer.stop()
        signed_out = self._signed_out_status()
        if signed_out is not None:
            self._set(signed_out)
            return
        self._want_queue = True
        self._set(PanelStatus(PanelState.NOTHING_PLAYING))
        if self.watching:
            self.look()

    def _set(self, status: PanelStatus) -> None:
        self._status = status
        self.status_changed.emit(status)


def _replace(status: PanelStatus, **changes: Any) -> PanelStatus:
    values = {name: getattr(status, name) for name in PanelStatus.__dataclass_fields__}
    values.update(changes)
    return PanelStatus(**values)


def _look(client: SpotifyClient, with_queue: bool) -> object:
    """On the worker: the player state, and the queue when asked for."""

    def work() -> _Seen:
        state = player.playback_state(client)
        upcoming = None
        if with_queue and state is not None and state.item is not None:
            upcoming = player.queue(client).upcoming
        return _Seen(state, upcoming)

    return _guarded(work)


def _send(client: SpotifyClient, command: Command, playing: bool) -> object:
    """On the worker: one button press, sent to the device Spotify is playing on."""

    def work() -> None:
        device = player.controllable_device(client)
        if command is Command.PLAY_PAUSE:
            (player.pause if playing else player.resume)(client, device.id)
        elif command is Command.NEXT:
            player.next_track(client, device.id)
        else:
            player.previous_track(client, device.id)

    return _guarded(work)


def _guarded(work: Callable[[], object]) -> object:
    """Run work on the worker; a Spotify error becomes its message, anything else a fixed one."""
    try:
        return work()
    except SignInRequired:
        return _Failed(SIGN_IN_AGAIN)
    except SpotifyError as error:
        return _Failed(str(error))
    except Exception as error:  # a bug of ours: logged by class only, never with data
        log.error("Now playing failed (%s)", type(error).__name__)
        return _Failed(UNEXPECTED)
