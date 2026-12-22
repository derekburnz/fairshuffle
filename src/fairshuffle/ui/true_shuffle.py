"""The True Shuffle toggle behind the tray menu (M6, P6-04).

The user listens to one of their playlists in the Spotify app as usual and ticks True Shuffle in
FairShuffle's tray menu. shuffle/session.py then deals that playlist a fair random order and puts
its next few songs in Spotify's queue, so Up next turns fair at once while the song on now plays out
untouched (V1-5, V1-23); unticking goes back to normal play. Like the account and shuffle
controllers, anything that talks to Spotify runs on Qt's thread pool and reports back through a
signal, and a generation number drops a result that arrives after the user moved on.

While it is on, a timer looks at Spotify every few seconds (WATCH_MS), and what it sees decides the
next step (session.look()). As each queued song comes on, the next song of the order is queued
behind the others (session.top_up()); a song the user picks plays out in its place; once the whole
order has played the playlist gets a fresh round; and a playlist the user starts in Spotify gets a
fresh fair order of its own (V1-6). Only if Spotify refuses to queue a song is a second timer set,
for the end of the last queued song, to hand the rest over as a song list. Albums, podcasts and
anything else are left alone, and the toggle stays on, waiting for the next playlist.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from fairshuffle.shuffle import session as true_shuffle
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

# How often to look at what Spotify plays while True Shuffle is on: often enough to catch a new
# playlist within its first song. One small read each time, and only while the tick is on.
WATCH_MS = 5_000
# The hand over starts this long before the song playing out ends: it reads the player, then
# waits on its worker until just before the end (session.PLAY_LEAD_MS).
HAND_OVER_EARLY_MS = 4_000
NEEDS_PLAYBACK_SIGN_IN = (
    'True Shuffle needs one more sign-in first: pick "Allow playback control" in the menu.'
)
NOT_SIGNED_IN = "Sign in to Spotify from the tray menu first."
START_FAILED = "True Shuffle couldn't start"
STOP_FAILED = "True Shuffle couldn't turn off"
HAND_OVER_FAILED = "True Shuffle couldn't take over"
ON = "True Shuffle is on"
WAITING = "It takes over as soon as you play one of your playlists in Spotify."
WAITING_FOR_YOURS = "It takes over when you play one of your own playlists."

log = logging.getLogger(__name__)

Runner = Callable[[Callable[[], Any], Callable[[Any], None]], None]


class ToggleState(Enum):
    OFF = auto()
    STARTING = auto()
    ON = auto()
    STOPPING = auto()


@dataclass(frozen=True)
class ToggleStatus:
    state: ToggleState
    message: str | None = field(default=None, repr=False)  # told to the user once, as a toast
    title: str | None = field(default=None, repr=False)
    warning: bool = False


@dataclass(frozen=True)
class _Failed:
    message: str


@dataclass(frozen=True)
class _Waiting:
    """Nothing to deal right now (session.NothingToPlay): True Shuffle stays on and waits."""

    message: str
    playlist_id: str | None = field(default=None, repr=False)


class TrueShuffleController(QObject):
    """Turns True Shuffle on and off, and keeps it following the user's playlists while on."""

    status_changed = Signal(object)  # a ToggleStatus

    def __init__(
        self,
        account: AccountController,
        runner: Runner = run_in_thread_pool,
        parent: QObject | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(parent)
        self._account = account
        self._run = runner
        self._sleep = sleep  # the hand over's wait for the end of the song, on its worker
        self._status = ToggleStatus(ToggleState.OFF)
        self._session: true_shuffle.Session | None = None
        self._generation = 0
        self._busy = False  # a look, a hand over or a fresh deal is under way on a worker
        self._passed_over: str | None = None  # a playing playlist True Shuffle can't take
        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(WATCH_MS)
        self.watch_timer.timeout.connect(self._watch)
        self.hand_over_timer = QTimer(self)
        self.hand_over_timer.setSingleShot(True)
        self.hand_over_timer.timeout.connect(self._hand_over)
        account.status_changed.connect(self._on_account_status)

    @property
    def status(self) -> ToggleStatus:
        return self._status

    @property
    def session(self) -> true_shuffle.Session | None:
        """The true shuffle dealt for the playlist on while the toggle is on; None otherwise,
        and while it waits for one of the user's playlists."""
        return self._session

    @property
    def on(self) -> bool:
        return self._status.state in (ToggleState.STARTING, ToggleState.ON)

    @property
    def turning_off(self) -> bool:
        return self._status.state is ToggleState.STOPPING

    def pause_for_play(self) -> None:
        """The picker's Play button (V1-19) is about to play a fresh fair order: stop looking and
        drop any hand over under way, so nothing sends the old order after the new one. The
        switch can't be flipped until resume_after_play()."""
        self._generation += 1
        self._stop_timers()
        self._busy = False
        self._passed_over = None
        self._set(ToggleStatus(ToggleState.STARTING))

    def resume_after_play(self, session: true_shuffle.Session | None) -> None:
        """Follow the order Play started, or carry on as before when it couldn't (None)."""
        if self._status.state is not ToggleState.STARTING:  # pragma: no cover  # signed out
            return
        if session is None:
            self._on(ToggleStatus(ToggleState.ON))
            return
        self._session = session
        self._set(ToggleStatus(ToggleState.ON))
        self.watch_timer.start()  # not a look at once: Spotify's reads can lag the new order

    def toggle(self, on: bool) -> None:
        """Turn True Shuffle on or off. Ignored while a change is already under way."""
        if self._status.state in (ToggleState.STARTING, ToggleState.STOPPING):
            return
        if on and self._status.state is ToggleState.OFF:
            self._start()
        elif not on and self._status.state is ToggleState.ON:
            self._stop()

    def _start(self) -> None:
        client = self._account.client
        account = self._account.status
        if client is None or account.state is not AccountState.SIGNED_IN:
            self._set(ToggleStatus(ToggleState.OFF, NOT_SIGNED_IN, START_FAILED, warning=True))
            return
        if not account.playback:
            self._set(
                ToggleStatus(ToggleState.OFF, NEEDS_PLAYBACK_SIGN_IN, START_FAILED, warning=True)
            )
            return
        self._begin(
            ToggleState.STARTING,
            lambda wanted: _dealt(lambda: true_shuffle.start(client, still_wanted=wanted)),
        )

    def _stop(self) -> None:
        client, session = self._account.client, self._session
        self._stop_timers()
        if client is None or session is None:
            self._generation += 1  # a look or a hand over under way is dropped
            self._off()
            return
        self._begin(
            ToggleState.STOPPING,
            lambda _wanted: _guarded(lambda: true_shuffle.stop(client, session)),
        )

    def _begin(self, state: ToggleState, job: Callable[[Callable[[], bool]], object]) -> None:
        self._generation += 1
        self._busy = False
        generation = self._generation
        wanted = self._wanted()
        self._set(ToggleStatus(state))
        self._run(lambda: job(wanted), lambda result: self._done(generation, state, result))

    def _done(self, generation: int, state: ToggleState, result: object) -> None:
        if generation != self._generation:  # signed out or quit meanwhile; this is stale
            return
        if isinstance(result, _Failed):  # a failed stop leaves our order on; the toast says why
            title = STOP_FAILED if state is ToggleState.STOPPING else START_FAILED
            self._off(ToggleStatus(ToggleState.OFF, result.message, title, warning=True))
            return
        if state is ToggleState.STOPPING:
            self._off(ToggleStatus(ToggleState.OFF))
            return
        if isinstance(result, _Waiting):
            self._passed_over = result.playlist_id
            self._on(ToggleStatus(ToggleState.ON, _waiting_text(result), ON))
            return
        if not isinstance(result, true_shuffle.Session):  # the job itself crashed; pool logged it
            self._off(ToggleStatus(ToggleState.OFF, UNEXPECTED, START_FAILED, warning=True))
            return
        self._session = result
        self._on(ToggleStatus(ToggleState.ON, _started_text(result), ON))

    def _on(self, status: ToggleStatus) -> None:
        self._set(status)
        self.watch_timer.start()
        self._watch()  # now, so a song that is nearly over still hands over on time

    # While on: look, hand over, follow a new playlist ------------------------------------------

    def _watch(self) -> None:
        """Look at what Spotify plays. A failed look changes nothing."""
        client, session = self._account.client, self._session
        if client is None or self._status.state is not ToggleState.ON or self._busy:
            return
        self._busy = True
        generation = self._generation
        self._run(lambda: _look(client, session), lambda seen: self._looked(generation, seen))

    def _looked(self, generation: int, seen: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if isinstance(seen, true_shuffle.Look):
            self._act(seen)

    def _act(self, seen: true_shuffle.Look) -> None:
        kind = seen.seen
        session = self._session
        check_queue = False
        if kind is true_shuffle.Seen.SONG_CHANGED and session is not None:
            if session.played_out:  # the whole order has played: a fresh round
                self.hand_over_timer.stop()
                self._deal_new(session.source_id)
                return
            # Any song but the first queued one: songs may have been skipped, or the queue
            # cleared in Spotify, so the top up reads Spotify's queue first.
            check_queue = bool(session.queued) and seen.song != session.queued[0]
            session = self._session = true_shuffle.adopt(session, seen.song)
        if kind in (true_shuffle.Seen.PLAYING_OUT, true_shuffle.Seen.SONG_CHANGED):
            hand_over_next = session is not None and session.hands_over and not session.queued
            self._arm(seen.ms_left if hand_over_next else None)
            if session is not None and (session.wants_more or check_queue):
                self._top_up(check_queue)
            return
        self.hand_over_timer.stop()
        if kind is true_shuffle.Seen.NEW_PLAYLIST and seen.playlist_id != self._passed_over:
            self._deal_new(seen.playlist_id)
        elif kind is true_shuffle.Seen.OTHER:
            self._passed_over = None  # coming back to that playlist later tries it again

    def _arm(self, ms_left: int | None) -> None:
        """Set the hand over for the end of the song playing out; paused, it waits."""
        if ms_left is None:
            self.hand_over_timer.stop()
            return
        self.hand_over_timer.start(max(0, ms_left - HAND_OVER_EARLY_MS))

    def _top_up(self, check_queue: bool) -> None:
        """Queue the next songs of the order behind the ones Spotify already holds."""
        client, session = self._account.client, self._session
        if client is None or session is None or self._busy:
            return
        self._busy = True
        generation = self._generation
        wanted = self._wanted()
        self._run(
            lambda: _guarded(
                lambda: true_shuffle.top_up(client, session, check_queue, still_wanted=wanted)
            ),
            lambda result: self._topped_up(generation, result),
        )

    def _topped_up(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if isinstance(result, true_shuffle.Session):
            self._session = result
            if result.hands_over and not result.queued:  # refused at once: back to V1-5
                self._watch()

    def _wanted(self) -> Callable[[], bool]:
        """For a worker started now: whether its work is still wanted. Turning True Shuffle off,
        signing out or a Play from the picker moves the generation on, so the worker sends no
        more commands after that."""
        generation = self._generation

        def wanted() -> bool:
            return generation == self._generation

        return wanted

    def _hand_over(self) -> None:
        client, session = self._account.client, self._session
        if (
            client is None
            or session is None
            or session.handed_over
            or self._status.state is not ToggleState.ON
        ):
            return
        if self._busy:  # a look is under way; its answer sets the timer again
            return
        self._busy = True
        generation = self._generation
        wanted = self._wanted()
        sleep = self._sleep
        self._run(
            lambda: _guarded(
                lambda: true_shuffle.hand_over(client, session, sleep=sleep, still_wanted=wanted)
            ),
            lambda result: self._handed_over(generation, result),
        )

    def _handed_over(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if isinstance(result, true_shuffle.Session):
            self._session = result
            return
        if isinstance(result, true_shuffle.Look):
            self._act(result)
            return
        message = result.message if isinstance(result, _Failed) else UNEXPECTED
        self._off(ToggleStatus(ToggleState.OFF, message, HAND_OVER_FAILED, warning=True))

    def _deal_new(self, playlist_id: str | None) -> None:
        """The user started a playlist in Spotify while True Shuffle is on, or ours has played
        to its end: deal it a fair order of its own, after the song on now."""
        client, previous = self._account.client, self._session
        if client is None:  # pragma: no cover  # only called after a look with a client
            return
        self._busy = True
        generation = self._generation
        wanted = self._wanted()
        log.info("A new round for a playlist while True Shuffle is on; dealing it a fair order")
        self._run(
            lambda: _dealt(
                lambda: true_shuffle.start(client, previous=previous, still_wanted=wanted)
            ),
            lambda result: self._dealt_new(generation, playlist_id, result),
        )

    def _dealt_new(self, generation: int, playlist_id: str | None, result: object) -> None:
        if generation != self._generation:
            return
        self._busy = False
        if isinstance(result, true_shuffle.Session):
            self._session = result
            self._set(ToggleStatus(ToggleState.ON, _started_text(result), ON))
            self._watch()
            return
        self._passed_over = playlist_id  # not again while it plays; the toast says why once
        if isinstance(result, _Waiting):
            self._set(ToggleStatus(ToggleState.ON, _waiting_text(result), ON))
        elif isinstance(result, _Failed):
            self._set(ToggleStatus(ToggleState.ON, result.message, START_FAILED, warning=True))

    def _on_account_status(self, status: AccountStatus) -> None:
        if status.state is not AccountState.SIGNED_IN and self._status.state is not ToggleState.OFF:
            self._generation += 1  # a start or stop under way loses its client anyway
            self._off()

    def _stop_timers(self) -> None:
        self.watch_timer.stop()
        self.hand_over_timer.stop()

    def _off(self, status: ToggleStatus | None = None) -> None:
        self._stop_timers()
        self._session = None
        self._passed_over = None
        self._busy = False
        self._set(status or ToggleStatus(ToggleState.OFF))

    def _set(self, status: ToggleStatus) -> None:
        self._status = status
        self.status_changed.emit(status)


def _guarded(work: Callable[[], object]) -> object:
    """Run work on the worker; a Spotify error becomes its message, anything else a fixed one."""
    try:
        return work()
    except SignInRequired:
        return _Failed("Spotify needs you to sign in again.")
    except SpotifyError as error:
        return _Failed(str(error))
    except Exception as error:  # a bug of ours: logged by class only, never with data
        log.error("True Shuffle failed (%s)", type(error).__name__)
        return _Failed(UNEXPECTED)


def _dealt(work: Callable[[], object]) -> object:
    """Like _guarded, but nothing to deal yet is a wait, not a failure."""

    def attempt() -> object:
        try:
            return work()
        except true_shuffle.NothingToPlay as nothing:
            return _Waiting(str(nothing), nothing.playlist_id)

    return _guarded(attempt)


def _look(client: SpotifyClient, session: true_shuffle.Session | None) -> true_shuffle.Look | None:
    """What Spotify plays, sorted by session.look(); None when Spotify couldn't be asked."""
    try:
        state = player.playback_state(client)
    except SpotifyError:
        return None
    return true_shuffle.look(state, session)


def _waiting_text(waiting: _Waiting) -> str:
    if waiting.playlist_id is None:
        return WAITING
    return f"{waiting.message} {WAITING_FOR_YOURS}"


def _started_text(session: true_shuffle.Session) -> str:
    songs = len(session.order) + len(session.queued)
    text = (
        f"{songs} {'song' if songs == 1 else 'songs'} in a fair random order, after the song "
        "playing now."
    )
    if session.queued:
        text += (
            " Spotify's Up next and Next follow it straight away: FairShuffle keeps the next "
            f"{'song' if len(session.queued) == 1 else f'{len(session.queued)} songs'} in "
            "Spotify's queue."
        )
    elif not session.queue_stopped:  # Spotify asked for a pause before the first song went in
        text += " Spotify's Up next follows it in a moment, as FairShuffle queues its next songs."
    else:
        text += " Next and Previous in Spotify follow it once that song ends."
    if session.left_for_later:
        text += (
            f" The other {session.left_for_later} wait for the next round, a fresh pick once "
            "these have played."
        )
    if session.skipped:
        text += (
            f" {session.skipped} local or unavailable "
            f"{'song was' if session.skipped == 1 else 'songs were'} left out."
        )
    return text
