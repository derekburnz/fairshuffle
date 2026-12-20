"""The cleaner picker (V1-3): the True Shuffle switch, covers on each row and the Spotify logo."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fakes.ui_fakes import FakeAccount, HeldJobs, playlist
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle.ui.covers import CoverLoader
from fairshuffle.ui.picker import COVER_ROLE, TRUE_SHUFFLE_TEXT, PlaylistPicker
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.spotify_logo import MIN_WIDTH, logo_pixmap, logo_svg
from fairshuffle.ui.switch import ToggleSwitch
from fairshuffle.ui.true_shuffle import ToggleState, ToggleStatus

COVER = "https://i.scdn.co/image/fakecover1"


class FakeToggle(QObject):
    """Stands in for TrueShuffleController: records what the switch asks for."""

    status_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.status = ToggleStatus(ToggleState.OFF)
        self.asked: list[bool] = []

    def toggle(self, on: bool) -> None:
        self.asked.append(on)

    def show(self, status: ToggleStatus) -> None:
        self.status = status
        self.status_changed.emit(status)


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    return FakeAccount()


@pytest.fixture
def toggle(qapp: QApplication) -> FakeToggle:
    return FakeToggle()


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def cover_jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def opened() -> list[QUrl]:
    return []


@pytest.fixture
def picker(
    qtbot: QtBot,
    account: FakeAccount,
    toggle: FakeToggle,
    jobs: HeldJobs,
    cover_jobs: HeldJobs,
    opened: list[QUrl],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[PlaylistPicker]:
    monkeypatch.setattr("fairshuffle.ui.playlists.user_id", lambda _client: "fakeuser")
    with_cover = playlist(1, "Road Trip", 60)
    object.__setattr__(with_cover, "image_url", COVER)
    shown = [with_cover, playlist(2, "Focus", 30)]
    monkeypatch.setattr(
        "fairshuffle.ui.playlists.list_editable_playlists", lambda _client, _owner: shown
    )
    lists = PlaylistController(account, runner=jobs)  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    covers = CoverLoader(runner=cover_jobs, fetch=lambda _url: teal())

    def opener(url: QUrl) -> bool:
        opened.append(url)
        return True

    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        opener=opener,
        covers=covers,
        true_shuffle=toggle,  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    lists.refresh()
    jobs.release()
    yield window
    window.hide()


def teal() -> QImage:
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    return image


def test_the_switch_sits_at_the_top_and_says_off(picker: PlaylistPicker) -> None:
    card = picker.true_shuffle
    assert card is not None
    layout = picker.layout()
    assert layout is not None and layout.indexOf(card) == 0
    assert not card.switch.isChecked()
    assert card.state_word.text() == "Off"
    assert card.detail.text() == TRUE_SHUFFLE_TEXT[ToggleState.OFF][1]
    assert card.switch.accessibleName() == "True Shuffle"


def test_flipping_the_switch_asks_the_same_toggle_as_the_tray(
    picker: PlaylistPicker, toggle: FakeToggle
) -> None:
    card = picker.true_shuffle
    assert card is not None
    card.switch.click()

    assert toggle.asked == [True]


@pytest.mark.parametrize(
    ("state", "checked", "enabled", "word"),
    [
        (ToggleState.OFF, False, True, "Off"),
        (ToggleState.STARTING, True, False, "On"),
        (ToggleState.ON, True, True, "On"),
        (ToggleState.STOPPING, False, False, "Off"),
    ],
)
def test_the_switch_follows_the_toggle_wherever_it_was_flipped(
    picker: PlaylistPicker,
    toggle: FakeToggle,
    state: ToggleState,
    checked: bool,
    enabled: bool,
    word: str,
) -> None:
    toggle.show(ToggleStatus(state))
    card = picker.true_shuffle
    assert card is not None

    assert card.switch.isChecked() is checked
    assert card.switch.isEnabled() is enabled
    assert card.state_word.text() == word
    assert card.detail.text() == TRUE_SHUFFLE_TEXT[state][1]
    assert card.switch.accessibleDescription() == card.detail.text()


def test_why_it_couldnt_start_shows_under_the_switch(
    picker: PlaylistPicker, toggle: FakeToggle
) -> None:
    toggle.show(ToggleStatus(ToggleState.OFF, "Open Spotify first.", "Couldn't", warning=True))
    card = picker.true_shuffle
    assert card is not None

    assert card.detail.text() == "Open Spotify first."
    assert not card.switch.isChecked()


def test_the_switch_hides_while_signed_out(picker: PlaylistPicker, account: FakeAccount) -> None:
    card = picker.true_shuffle
    assert card is not None
    picker.show()
    assert card.isVisible()

    account.sign_out()

    assert not card.isVisible()


def test_without_true_shuffle_there_is_no_switch(
    qtbot: QtBot, account: FakeAccount, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fairshuffle.ui.playlists.user_id", lambda _client: "fakeuser")
    lists = PlaylistController(account, runner=HeldJobs())  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    window = PlaylistPicker(account, lists, shuffles)  # type: ignore[arg-type]
    qtbot.addWidget(window)

    assert window.true_shuffle is None


def test_each_row_carries_its_cover_link(picker: PlaylistPicker) -> None:
    model = picker.filtered
    assert model.index(0, 0).data(COVER_ROLE) == COVER
    assert model.index(1, 0).data(COVER_ROLE) is None


def test_drawing_the_list_downloads_the_covers_on_screen(
    picker: PlaylistPicker, cover_jobs: HeldJobs
) -> None:
    picker.show()
    picker.list.viewport().grab()  # draws the rows on screen, as Windows would

    assert len(cover_jobs.jobs) == 1  # only the row that has a cover asks for one
    cover_jobs.release()
    assert picker.covers.cover(COVER) is not None


def test_the_spotify_logo_opens_the_selected_playlist(
    picker: PlaylistPicker, opened: list[QUrl]
) -> None:
    picker.spotify_logo.click()

    assert opened == [QUrl("spotify:playlist:fakeplaylist1")]


def test_the_logo_is_never_drawn_below_spotifys_minimum(qapp: QApplication) -> None:
    pixmap = logo_pixmap(10, white=False)

    assert not pixmap.isNull()
    assert pixmap.width() == MIN_WIDTH


def test_the_white_logo_differs_from_the_black_one_only_in_colour() -> None:
    black, white = logo_svg(False), logo_svg(True)

    assert black != white
    assert white.replace(b"fill:#fff;", b"") == black


def test_the_switch_is_a_checkable_button_with_a_name(qapp: QApplication) -> None:
    switch = ToggleSwitch("True Shuffle")

    assert switch.isCheckable()
    assert switch.accessibleName() == "True Shuffle"
    switch.click()
    assert switch.isChecked()


def test_shuffle_is_filled_with_the_accent_colour(picker: PlaylistPicker) -> None:
    accent = picker.palette().color(QPalette.ColorRole.Accent).name()

    assert f"background-color: {accent}" in picker.shuffle_button.styleSheet()
    assert picker.shuffle_button.isDefault()
