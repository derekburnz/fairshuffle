"""The True Shuffle toggle (ui/true_shuffle.py) and its tick box in the tray menu."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtWidgets import QApplication

from fairshuffle.shuffle import session as true_shuffle
from fairshuffle.spotify import player
from fairshuffle.spotify.errors import (
    DeviceRestricted,
    NoActiveDevice,
    PlayerRefused,
    PremiumRequired,
    RateLimited,
    SignInRequired,
    SpotifyError,
)
from fairshuffle.ui import true_shuffle as toggle_module
from fairshuffle.ui.account import UNEXPECTED, AccountState, AccountStatus
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.tray import TRUE_SHUFFLE, TrayIcon
from fairshuffle.ui.true_shuffle import (
    HAND_OVER_EARLY_MS,
    HAND_OVER_FAILED,
    NEEDS_PLAYBACK_SIGN_IN,
    NOT_SIGNED_IN,
    ON,
    START_FAILED,
    STOP_FAILED,
    WAITING,
    WAITING_FOR_YOURS,
    ToggleState,
    ToggleStatus,
    TrueShuffleController,
)


def session(**changes: Any) -> true_shuffle.Session:
    values: dict[str, Any] = {
        "source_id": "fakeplaylist1",
        "order": ("spotify:track:fakesong1", "spotify:track:fakesong2"),
        "original": ("spotify:track:fakesong2", "spotify:track:fakesong1"),
        "skipped": 0,
        "left_for_later": 0,
        "shuffle_was_on": True,
        "device_id": "fake-device-1",
        "waiting_on": "spotify:track:fakesong3",
    }
    values.update(changes)
    return true_shuffle.Session(**values)


Seen = true_shuffle.Seen
Look = true_shuffle.Look


class FakeSessions:
    """Stands in for shuffle/session.py: records calls, returns or raises what the test sets."""

    def __init__(self) -> None:
        self.started: list[true_shuffle.Session | None] = []  # the previous session of each
        self.stopped: list[true_shuffle.Session] = []
        self.handed: list[true_shuffle.Session] = []
        self.start_result: object = session()
        self.stop_result: object = True
        self.hand_over_result: object = None  # None: the session, handed over
        self.seen: object = Look(Seen.PLAYING_OUT, ms_left=None)  # paused, by default
        self.wanted: list[bool] = []

    def start(
        self, _client: object, previous: true_shuffle.Session | None = None
    ) -> true_shuffle.Session:
        self.started.append(previous)
        if isinstance(self.start_result, BaseException):
            raise self.start_result
        return self.start_result  # type: ignore[return-value]

    def stop(self, _client: object, ended: true_shuffle.Session) -> bool:
        self.stopped.append(ended)
        if isinstance(self.stop_result, BaseException):
            raise self.stop_result
        return bool(self.stop_result)

    def hand_over(
        self, _client: object, waiting: true_shuffle.Session, sleep: Any, still_wanted: Any
    ) -> object:
        self.handed.append(waiting)
        self.wanted.append(still_wanted())
        if isinstance(self.hand_over_result, BaseException):
            raise self.hand_over_result
        if self.hand_over_result is None:
            return replace(waiting, handed_over=True, confirmed=True)
        return self.hand_over_result


@pytest.fixture
def sessions(monkeypatch: pytest.MonkeyPatch) -> FakeSessions:
    fake = FakeSessions()
    monkeypatch.setattr(true_shuffle, "start", fake.start)
    monkeypatch.setattr(true_shuffle, "stop", fake.stop)
    monkeypatch.setattr(true_shuffle, "hand_over", fake.hand_over)
    monkeypatch.setattr(toggle_module, "_look", lambda _client, _session: fake.seen)
    return fake


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    return FakeAccount()


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def seen() -> list[ToggleStatus]:
    return []


@pytest.fixture
def toggle(
    account: FakeAccount, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> TrueShuffleController:
    controller = TrueShuffleController(account, runner=jobs)  # type: ignore[arg-type]
    controller.status_changed.connect(seen.append)
    return controller


def states(seen: list[ToggleStatus]) -> list[ToggleState]:
    return [status.state for status in seen]


def settle(jobs: HeldJobs) -> None:
    """Run every job waiting, and any job those add, as the thread pool would."""
    for _ in range(20):
        if not jobs.jobs:
            return
        jobs.release()
    raise AssertionError("jobs kept coming")


def turned_on(toggle: TrueShuffleController, jobs: HeldJobs) -> None:
    toggle.toggle(True)
    settle(jobs)
    assert toggle.status.state is ToggleState.ON


def test_ticking_it_deals_an_order_for_the_end_of_the_song(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    toggle.toggle(True)
    assert toggle.status.state is ToggleState.STARTING

    jobs.release()

    assert states(seen) == [ToggleState.STARTING, ToggleState.ON]
    assert seen[-1].title == ON
    assert seen[-1].message is not None
    assert "2 songs in a fair random order, from the end of the song playing now" in (
        seen[-1].message
    )
    assert sessions.started == [None]
    assert toggle.watch_timer.isActive()
    assert len(jobs.jobs) == 1  # and a first look at Spotify straight away


def test_unticking_it_goes_back_to_normal(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)

    toggle.toggle(False)
    settle(jobs)

    assert states(seen)[-2:] == [ToggleState.STOPPING, ToggleState.OFF]
    assert sessions.stopped == [sessions.start_result]
    assert not toggle.watch_timer.isActive()
    assert not toggle.hand_over_timer.isActive()


def test_a_start_spotify_refuses_says_why_and_stays_off(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    sessions.start_result = NoActiveDevice("Open the Spotify app first.")

    toggle.toggle(True)
    settle(jobs)

    assert seen[-1] == ToggleStatus(
        ToggleState.OFF, "Open the Spotify app first.", START_FAILED, warning=True
    )
    assert not toggle.watch_timer.isActive()


def test_a_bug_of_ours_shows_a_fixed_message(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    sessions.start_result = KeyError("fakesong1")

    toggle.toggle(True)
    settle(jobs)

    assert seen[-1] == ToggleStatus(ToggleState.OFF, UNEXPECTED, START_FAILED, warning=True)


# The player states (#115): each refusal from Spotify reaches the user as its own message.


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (NoActiveDevice(player.NO_DEVICE), player.NO_DEVICE),
        (PremiumRequired(player.PREMIUM), player.PREMIUM),
        (DeviceRestricted(player.RESTRICTED), player.RESTRICTED),
        (
            PlayerRefused("Spotify refused that playback command."),
            "Spotify refused that playback command.",
        ),
        (RateLimited("Spotify asked FairShuffle to slow down.", 30.0, False), "Spotify asked"),
        (SignInRequired("expired"), "Spotify needs you to sign in again."),
    ],
    ids=[
        "no-spotify-app",
        "not-premium",
        "restricted-device",
        "refused",
        "rate-limited",
        "signed-out-by-spotify",
    ],
)
def test_each_player_state_has_its_own_message(
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    seen: list[ToggleStatus],
    sessions: FakeSessions,
    error: SpotifyError,
    message: str,
) -> None:
    sessions.start_result = error

    toggle.toggle(True)
    settle(jobs)

    status = seen[-1]
    assert status.state is ToggleState.OFF
    assert status.message is not None and status.message.startswith(message)
    assert status.title == START_FAILED
    assert status.warning


@pytest.mark.parametrize(
    ("nothing", "message"),
    [
        (true_shuffle.NothingToPlay(true_shuffle.NOT_A_PLAYLIST), WAITING),
        (
            true_shuffle.NothingToPlay(true_shuffle.NOT_YOURS, "fakeplaylist1"),
            f"{true_shuffle.NOT_YOURS} {WAITING_FOR_YOURS}",
        ),
        (
            true_shuffle.NothingToPlay(true_shuffle.ONLY_LOCAL, "fakeplaylist1"),
            f"{true_shuffle.ONLY_LOCAL} {WAITING_FOR_YOURS}",
        ),
    ],
    ids=["nothing-playing", "someone-elses-playlist", "only-local-files"],
)
def test_with_nothing_to_deal_yet_it_stays_on_and_waits(
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    seen: list[ToggleStatus],
    sessions: FakeSessions,
    nothing: true_shuffle.NothingToPlay,
    message: str,
) -> None:
    sessions.start_result = nothing
    sessions.seen = Look(Seen.OTHER)

    turned_on(toggle, jobs)

    assert ToggleStatus(ToggleState.ON, message, ON) in seen
    assert not seen[-1].warning
    assert toggle.session is None
    assert toggle.watch_timer.isActive()


def test_a_failed_stop_says_why(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)
    sessions.stop_result = SpotifyError("Couldn't reach Spotify.")

    toggle.toggle(False)
    settle(jobs)

    assert seen[-1] == ToggleStatus(
        ToggleState.OFF, "Couldn't reach Spotify.", STOP_FAILED, warning=True
    )


def test_unticking_while_it_waits_for_a_playlist_sends_nothing(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    sessions.start_result = true_shuffle.NothingToPlay(true_shuffle.NOT_A_PLAYLIST)
    sessions.seen = Look(Seen.OTHER)
    turned_on(toggle, jobs)

    toggle.toggle(False)

    assert seen[-1] == ToggleStatus(ToggleState.OFF)
    assert sessions.stopped == []
    assert jobs.jobs == []


def test_signed_out_it_asks_to_sign_in(
    account: FakeAccount, toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus]
) -> None:
    account.sign_out()

    toggle.toggle(True)

    assert seen == [ToggleStatus(ToggleState.OFF, NOT_SIGNED_IN, START_FAILED, warning=True)]
    assert jobs.jobs == []


def test_an_old_sign_in_is_pointed_at_allow_playback_control(
    account: FakeAccount, toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus]
) -> None:
    account.status = AccountStatus(AccountState.SIGNED_IN, playback=False)

    toggle.toggle(True)

    assert seen == [
        ToggleStatus(ToggleState.OFF, NEEDS_PLAYBACK_SIGN_IN, START_FAILED, warning=True)
    ]
    assert jobs.jobs == []


def test_clicks_while_it_is_changing_are_ignored(
    toggle: TrueShuffleController, jobs: HeldJobs
) -> None:
    toggle.toggle(True)
    toggle.toggle(False)
    toggle.toggle(True)

    assert len(jobs.jobs) == 1


# The hand over at the end of the song (V1-5)


def test_the_song_playing_out_sets_the_hand_over_for_its_end(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=30_000)

    turned_on(toggle, jobs)

    assert toggle.hand_over_timer.isActive()
    assert toggle.hand_over_timer.isSingleShot()
    assert toggle.hand_over_timer.interval() == 30_000 - HAND_OVER_EARLY_MS


def test_a_song_nearly_over_hands_over_at_once(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=1_000)

    turned_on(toggle, jobs)

    assert toggle.hand_over_timer.interval() == 0


def test_paused_it_waits_with_no_hand_over_set(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=None)

    turned_on(toggle, jobs)

    assert not toggle.hand_over_timer.isActive()
    assert toggle.status.state is ToggleState.ON


def test_at_the_end_of_the_song_our_order_takes_over(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=3_000)
    turned_on(toggle, jobs)

    toggle.hand_over_timer.timeout.emit()
    settle(jobs)

    assert sessions.handed == [sessions.start_result]
    assert sessions.wanted == [True]
    assert toggle.session is not None and toggle.session.handed_over
    assert toggle.status.state is ToggleState.ON


def test_a_hand_over_too_early_sets_the_timer_again(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=3_000)
    turned_on(toggle, jobs)
    sessions.hand_over_result = Look(Seen.PLAYING_OUT, ms_left=10_000)  # the user scrubbed back

    toggle.hand_over_timer.timeout.emit()
    settle(jobs)

    assert toggle.hand_over_timer.interval() == 10_000 - HAND_OVER_EARLY_MS
    assert toggle.session is not None and not toggle.session.handed_over


def test_while_queued_songs_are_still_to_come_no_hand_over_is_set(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.start_result = session(queued=("spotify:track:fakesong4", "spotify:track:fakesong5"))
    sessions.seen = Look(Seen.SONG_CHANGED, song="spotify:track:fakesong4", ms_left=3_000)

    turned_on(toggle, jobs)

    assert toggle.session is not None
    assert toggle.session.queued == ("spotify:track:fakesong5",)
    assert not toggle.hand_over_timer.isActive()  # the last queued song hands over

    sessions.seen = Look(Seen.SONG_CHANGED, song="spotify:track:fakesong5", ms_left=3_000)
    toggle.watch_timer.timeout.emit()
    settle(jobs)

    assert toggle.session.queued == ()
    assert toggle.hand_over_timer.isActive()


def test_a_song_that_comes_on_first_plays_out_instead(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.SONG_CHANGED, song="spotify:track:fakesong1", ms_left=100_000)

    turned_on(toggle, jobs)

    assert toggle.session is not None
    assert toggle.session.waiting_on == "spotify:track:fakesong1"
    assert toggle.session.order == ("spotify:track:fakesong2",)
    assert toggle.hand_over_timer.interval() == 100_000 - HAND_OVER_EARLY_MS


def test_unticked_while_the_hand_over_waits_the_play_is_called_off(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=3_000)
    turned_on(toggle, jobs)
    toggle.hand_over_timer.timeout.emit()  # the hand over is under way on its worker

    toggle.toggle(False)
    settle(jobs)

    assert sessions.wanted == [False]
    assert seen[-1] == ToggleStatus(ToggleState.OFF)


def test_a_failed_hand_over_turns_it_off_and_says_why(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=3_000)
    turned_on(toggle, jobs)
    sessions.hand_over_result = PlayerRefused("Spotify refused that playback command.")

    toggle.hand_over_timer.timeout.emit()
    settle(jobs)

    assert seen[-1] == ToggleStatus(
        ToggleState.OFF,
        "Spotify refused that playback command.",
        HAND_OVER_FAILED,
        warning=True,
    )


def test_one_look_at_a_time(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)

    toggle.watch_timer.timeout.emit()
    toggle.watch_timer.timeout.emit()
    toggle.hand_over_timer.timeout.emit()

    assert len(jobs.jobs) == 1


# Following the user's playlists while on (V1-6)


def test_a_playlist_started_while_on_gets_a_fair_order_of_its_own(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)
    first = toggle.session
    sessions.seen = Look(Seen.NEW_PLAYLIST, playlist_id="fakeplaylist2")
    sessions.start_result = session(source_id="fakeplaylist2")

    toggle.watch_timer.timeout.emit()
    jobs.release()  # the look sees the new playlist
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=None)
    settle(jobs)

    assert sessions.started == [None, first]  # the new one carries the shuffle setting over
    assert toggle.session is not None and toggle.session.source_id == "fakeplaylist2"
    assert ToggleState.STARTING not in states(seen)[2:]  # the tick stays on throughout
    assert seen[-1].state is ToggleState.ON and seen[-1].title == ON


def test_ticked_with_nothing_playing_it_takes_the_next_playlist(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions
) -> None:
    sessions.start_result = true_shuffle.NothingToPlay(true_shuffle.NOT_A_PLAYLIST)
    sessions.seen = Look(Seen.OTHER)
    turned_on(toggle, jobs)
    sessions.start_result = session()
    sessions.seen = Look(Seen.NEW_PLAYLIST, playlist_id="fakeplaylist1")

    toggle.watch_timer.timeout.emit()
    jobs.release()  # the look sees the new playlist
    sessions.seen = Look(Seen.PLAYING_OUT, ms_left=None)
    settle(jobs)

    assert toggle.session == sessions.start_result


def test_a_playlist_it_cant_take_is_explained_once_then_left_alone(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)
    sessions.seen = Look(Seen.NEW_PLAYLIST, playlist_id="fakeplaylist2")
    sessions.start_result = true_shuffle.NothingToPlay(true_shuffle.NOT_YOURS, "fakeplaylist2")

    toggle.watch_timer.timeout.emit()
    settle(jobs)
    toggle.watch_timer.timeout.emit()
    settle(jobs)

    assert len(sessions.started) == 2  # the tick, then the new playlist once
    assert [status.message for status in seen].count(
        f"{true_shuffle.NOT_YOURS} {WAITING_FOR_YOURS}"
    ) == 1
    assert toggle.status.state is ToggleState.ON

    sessions.seen = Look(Seen.OTHER)  # something else, then that playlist again
    toggle.watch_timer.timeout.emit()
    settle(jobs)
    sessions.seen = Look(Seen.NEW_PLAYLIST, playlist_id="fakeplaylist2")
    toggle.watch_timer.timeout.emit()
    settle(jobs)

    assert len(sessions.started) == 3


def test_a_failed_fresh_deal_warns_and_stays_on(
    toggle: TrueShuffleController, jobs: HeldJobs, seen: list[ToggleStatus], sessions: FakeSessions
) -> None:
    turned_on(toggle, jobs)
    sessions.seen = Look(Seen.NEW_PLAYLIST, playlist_id="fakeplaylist2")
    sessions.start_result = SpotifyError("Couldn't reach Spotify.")

    toggle.watch_timer.timeout.emit()
    settle(jobs)

    assert seen[-1] == ToggleStatus(
        ToggleState.ON, "Couldn't reach Spotify.", START_FAILED, warning=True
    )


@pytest.mark.parametrize(
    "look", [Look(Seen.OTHER), Look(Seen.OURS), None], ids=["something-else", "ours", "couldnt-ask"]
)
def test_it_stays_on_whatever_else_spotify_plays(
    toggle: TrueShuffleController, jobs: HeldJobs, sessions: FakeSessions, look: object
) -> None:
    turned_on(toggle, jobs)
    sessions.seen = look

    toggle.watch_timer.timeout.emit()
    settle(jobs)

    assert toggle.status.state is ToggleState.ON
    assert sessions.started == [None]
    assert not toggle.hand_over_timer.isActive()


def test_signing_out_turns_it_off_and_drops_a_late_result(
    account: FakeAccount,
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    seen: list[ToggleStatus],
) -> None:
    toggle.toggle(True)

    account.sign_out()
    settle(jobs)

    assert states(seen) == [ToggleState.STARTING, ToggleState.OFF]
    assert not toggle.watch_timer.isActive()


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"order": ("spotify:track:fakesong1",)}, "1 song in"),
        ({"left_for_later": 700}, "The other 700 wait for next time: start the playlist again"),
        ({"skipped": 1}, "1 local or unavailable song was left out"),
        ({"skipped": 3}, "3 local or unavailable songs were left out"),
        (
            {"queued": ("spotify:track:fakesong4",) * 10},
            "12 songs in a fair random order, from the end of the song playing now. The first 10 "
            "are in Spotify's queue already",
        ),
    ],
)
def test_the_on_message_says_what_happened(changes: dict[str, Any], expected: str) -> None:
    assert expected in toggle_module._started_text(session(**changes))


# The tick box in the tray menu


@pytest.fixture
def tray(account: FakeAccount, toggle: TrueShuffleController) -> Iterator[TrayIcon]:
    icon = TrayIcon(quit_app=lambda: None, account=account, true_shuffle=toggle)  # type: ignore[arg-type]
    yield icon
    icon.hide()


def test_the_tick_box_shows_only_while_signed_in(account: FakeAccount, tray: TrayIcon) -> None:
    tray.show_account_status(account.status)
    assert tray.true_shuffle_action.isVisible()
    assert tray.true_shuffle_action.isCheckable()

    account.sign_out()
    tray.show_account_status(account.status)
    assert not tray.true_shuffle_action.isVisible()


def test_the_tick_box_follows_the_toggle(
    tray: TrayIcon, toggle: TrueShuffleController, jobs: HeldJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(tray, "showMessage", lambda title, *_: shown.append(title))

    tray.true_shuffle_action.trigger()  # ticks it
    assert tray.true_shuffle_action.isChecked()
    assert not tray.true_shuffle_action.isEnabled()
    assert tray.true_shuffle_action.text() == "True Shuffle (starting…)"

    jobs.release()
    assert tray.true_shuffle_action.isChecked()
    assert tray.true_shuffle_action.isEnabled()
    assert tray.true_shuffle_action.text() == TRUE_SHUFFLE
    assert shown == ["True Shuffle is on"]

    tray.true_shuffle_action.trigger()  # unticks it
    settle(jobs)
    assert not tray.true_shuffle_action.isChecked()


def test_a_refused_start_unticks_the_box_and_warns(
    tray: TrayIcon,
    jobs: HeldJobs,
    sessions: FakeSessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(tray, "showMessage", lambda _title, text, *_: shown.append(text))
    sessions.start_result = NoActiveDevice("Open the Spotify app first.")

    tray.true_shuffle_action.trigger()
    settle(jobs)

    assert not tray.true_shuffle_action.isChecked()
    assert shown == ["Open the Spotify app first."]


def test_the_picker_switch_and_the_tick_box_stay_in_step(
    account: FakeAccount, toggle: TrueShuffleController, jobs: HeldJobs
) -> None:
    lists = PlaylistController(account, runner=HeldJobs())  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    tray = TrayIcon(
        quit_app=lambda: None,
        account=account,  # type: ignore[arg-type]
        playlists=lists,
        shuffles=shuffles,
        true_shuffle=toggle,
    )
    tray.show_picker()
    picker = tray.picker
    assert picker is not None and picker.true_shuffle is not None
    switch = picker.true_shuffle.switch

    switch.click()  # on from the picker
    jobs.release()
    assert tray.true_shuffle_action.isChecked()

    tray.true_shuffle_action.trigger()  # off from the tray menu
    jobs.release()
    assert not switch.isChecked()
    picker.close()
    tray.hide()
