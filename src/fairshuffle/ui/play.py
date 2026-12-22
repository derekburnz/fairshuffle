"""The Play button on each playlist in the picker (V1-19).

PlayController starts shuffle/play.py on Qt's thread pool and says how it goes, one playlist at a
time. With True Shuffle on it hands the new order to the TrueShuffleController, which follows it
from there exactly as if the user had started the playlist in Spotify.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from fairshuffle.shuffle.play import PlayCancelled, Played, SpotifyApp, play_playlist
from fairshuffle.spotify.desktop import DesktopApp
from fairshuffle.spotify.errors import SignInRequired, SpotifyError
from fairshuffle.spotify.models import Playlist
from fairshuffle.ui.account import (
    UNEXPECTED,
    AccountController,
    AccountState,
    AccountStatus,
    Runner,
    run_in_thread_pool,
)
from fairshuffle.ui.true_shuffle import TrueShuffleController

NOT_SIGNED_IN = "Sign in to Spotify from the tray menu first."
NEEDS_PLAYBACK_SIGN_IN = (
    'Play needs one more sign-in first: pick "Allow playback control" in the tray menu.'
)
SIGN_IN_AGAIN = "Spotify needs you to sign in again. Pick Sign in again in the tray menu."
TRUE_SHUFFLE_BUSY = "True Shuffle is still turning off. Press Play again in a moment."

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlayFinished:
    """How a press of Play ended: message is set when it couldn't play."""

    playlist: Playlist = field(repr=False)
    fair: bool  # True Shuffle was on, so it plays in a fair random order
    message: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _Failed:
    message: str


class PlayController(QObject):
    """Plays a playlist in the user's Spotify app, starting Spotify in the background if needed."""

    starting_changed = Signal(object)  # the Playlist being started, None once it plays or fails
    finished = Signal(object)  # a PlayFinished

    def __init__(
        self,
        account: AccountController,
        true_shuffle: TrueShuffleController | None = None,
        app: SpotifyApp | None = None,
        runner: Runner = run_in_thread_pool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._account = account
        self._true_shuffle = true_shuffle
        self._app: SpotifyApp = DesktopApp() if app is None else app
        self._run = runner
        self._starting: Playlist | None = None
        self._generation = 0
        self._cancel = threading.Event()  # set to end the wait for Spotify to start
        account.status_changed.connect(self._on_account_status)

    @property
    def starting(self) -> Playlist | None:
        return self._starting

    def play(self, playlist: Playlist) -> None:
        """Play playlist now. Ignored while another is being started."""
        if self._starting is not None:
            return
        client = self._account.client
        account = self._account.status
        if client is None or account.state is not AccountState.SIGNED_IN:
            self.finished.emit(PlayFinished(playlist, False, NOT_SIGNED_IN))
            return
        if not account.playback:
            self.finished.emit(PlayFinished(playlist, False, NEEDS_PLAYBACK_SIGN_IN))
            return
        toggle = self._true_shuffle
        fair = toggle is not None and toggle.on
        previous = None
        if toggle is not None and fair:
            previous = toggle.session
            toggle.pause_for_play()
        elif toggle is not None and toggle.turning_off:
            self.finished.emit(PlayFinished(playlist, False, TRUE_SHUFFLE_BUSY))
            return
        self._generation += 1
        generation = self._generation
        app = self._app
        cancel = self._cancel = threading.Event()

        def sleep(seconds: float) -> None:
            if cancel.wait(seconds):
                raise PlayCancelled("Cancelled.")

        def work() -> Played:
            return play_playlist(
                client, playlist.id, app, fair=fair, previous=previous, sleep=sleep
            )

        self._set_starting(playlist)
        self._run(
            lambda: _guarded(work),
            lambda result: self._done(generation, playlist, fair, result),
        )

    def show_spotify(self) -> None:
        """Before Open in Spotify: a window hidden when Play started Spotify goes back on the
        taskbar, so the link has a window to open in."""
        self._app.bring_back()

    def shutdown(self) -> None:
        """At Quit: stop waiting for Spotify, so FairShuffle closes at once."""
        self._generation += 1
        self._cancel.set()

    def _done(self, generation: int, playlist: Playlist, fair: bool, result: object) -> None:
        if generation != self._generation:  # signed out meanwhile
            return
        played = result if isinstance(result, Played) else None
        if fair and self._true_shuffle is not None:
            self._true_shuffle.resume_after_play(played.session if played is not None else None)
        message = None
        if played is None:
            message = result.message if isinstance(result, _Failed) else UNEXPECTED
        self._set_starting(None)
        self.finished.emit(PlayFinished(playlist, fair, message))

    def _on_account_status(self, status: AccountStatus) -> None:
        if status.state is not AccountState.SIGNED_IN and self._starting is not None:
            self.shutdown()  # its client is closed; True Shuffle turns itself off
            self._set_starting(None)

    def _set_starting(self, playlist: Playlist | None) -> None:
        self._starting = playlist
        self.starting_changed.emit(playlist)


def _guarded(work: Callable[[], object]) -> object:
    """Run work on the worker; a Spotify error becomes its message, anything else a fixed one."""
    try:
        return work()
    except SignInRequired:
        return _Failed(SIGN_IN_AGAIN)
    except SpotifyError as error:
        return _Failed(str(error))
    except Exception as error:  # a bug of ours: logged by class only, never with data
        log.error("Play failed (%s)", type(error).__name__)
        return _Failed(UNEXPECTED)
