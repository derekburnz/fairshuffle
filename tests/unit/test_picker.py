"""The playlist picker window (D11 B): what it lists, search, keyboard and status lines."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

import pytest
from fakes.ui_fakes import FakeAccount, HeldJobs, playlist
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem
from pytestqt.qtbot import QtBot

from fairshuffle.spotify.errors import SpotifyUnavailable
from fairshuffle.ui.picker import (
    COUNT_ROLE,
    EMPTY,
    KEPT_LIST,
    LOAD_FAILED,
    MAX_QUERY_SHOWN,
    ROW_HEIGHT,
    SIGNED_OUT,
    UNTITLED,
    PlaylistPicker,
    PlaylistRowDelegate,
    count_text,
    list_summary,
    no_match,
    row_text_colour,
)
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import ShuffleController


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    return FakeAccount()


@pytest.fixture
def lists(
    account: FakeAccount, jobs: HeldJobs, monkeypatch: pytest.MonkeyPatch
) -> PlaylistController:
    monkeypatch.setattr("fairshuffle.ui.playlists.user_id", lambda _client: "fakeuser")
    return PlaylistController(account, runner=jobs)  # type: ignore[arg-type]


@pytest.fixture
def shuffles(account: FakeAccount) -> ShuffleController:
    return ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]


@pytest.fixture
def picker(
    qtbot: QtBot, account: FakeAccount, lists: PlaylistController, shuffles: ShuffleController
) -> Iterator[PlaylistPicker]:
    window = PlaylistPicker(account, lists, shuffles)  # type: ignore[arg-type]
    qtbot.addWidget(window)
    yield window
    window.hide()


def load(
    jobs: HeldJobs,
    monkeypatch: pytest.MonkeyPatch,
    lists: PlaylistController,
    playlists: Sequence[object],
) -> None:
    monkeypatch.setattr(
        "fairshuffle.ui.playlists.list_editable_playlists", lambda _client, _owner: playlists
    )
    lists.refresh()
    jobs.release()


def shown_names(picker: PlaylistPicker) -> list[str]:
    model = picker.list.model()
    return [str(model.index(row, 0).data()) for row in range(model.rowCount())]


@pytest.mark.parametrize(
    ("count", "text"), [(None, ""), (0, "0 items"), (1, "1 item"), (1204, "1,204 items")]
)
def test_item_counts_read_naturally(count: int | None, text: str) -> None:
    assert count_text(count) == text


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (0, "0 playlists you can edit"),
        (1, "1 playlist you can edit"),
        (12, "12 playlists you can edit"),
    ],
)
def test_the_summary_line_reads_naturally(count: int, text: str) -> None:
    assert list_summary(count) == text


def test_the_window_matches_the_v1_3_layout(picker: PlaylistPicker) -> None:
    assert picker.windowTitle() == "FairShuffle"
    assert (picker.width(), picker.height()) == (440, 600)
    assert picker.heading.text() == "Your playlists"
    assert picker.search.placeholderText() == "Search playlists"
    assert picker.refresh_button.text() == "&Refresh"
    assert picker.shuffle_button.text() == "&Shuffle"


def test_shuffle_waits_for_a_playlist(picker: PlaylistPicker) -> None:
    assert not picker.shuffle_button.isEnabled()
    assert not picker.undo_button.isEnabled()


def test_opening_loads_the_list_and_focuses_search(
    picker: PlaylistPicker, jobs: HeldJobs, qtbot: QtBot
) -> None:
    picker.open()

    assert picker.isVisible()
    assert len(jobs.jobs) == 1
    assert picker.status_label.text() == "Loading your playlists…"
    assert not picker.refresh_button.isEnabled()
    qtbot.waitUntil(lambda: picker.search.hasFocus())


def test_the_list_shows_names_counts_and_a_summary(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "Morning Run", 64), playlist(2, "", None)])

    assert shown_names(picker) == ["Morning Run", UNTITLED]
    first = picker.list.model().index(0, 0)
    assert first.data(COUNT_ROLE) == "64 items"
    assert first.data(Qt.ItemDataRole.ToolTipRole) == "<p>Morning Run<br>\n64 items</p>"  # our HTML
    assert first.data(Qt.ItemDataRole.AccessibleTextRole) == "Morning Run, 64 items"
    second = picker.list.model().index(1, 0)
    assert second.data(Qt.ItemDataRole.AccessibleTextRole) == UNTITLED
    assert picker.status_label.text() == "2 playlists you can edit"
    assert picker.refresh_button.isEnabled()
    assert picker.selected_playlist_id() == "fakeplaylist1"  # the first row starts selected


def test_names_are_shown_as_text_not_markup(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "<b>Bold & Co</b>")])

    assert shown_names(picker) == ["<b>Bold & Co</b>"]


@pytest.mark.parametrize(
    "name", ["<b>Bold</b>", '<img src="file:///C:/x.png">', '<a href="https://example.com">x</a>']
)
def test_a_name_that_looks_like_html_is_escaped_in_the_tooltip(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    # A collaborative playlist can be named by someone else, and Qt shows HTML-like tooltips
    # as HTML.
    load(jobs, monkeypatch, lists, [playlist(1, name)])

    tooltip = picker.list.model().index(0, 0).data(Qt.ItemDataRole.ToolTipRole)
    assert "&lt;" in tooltip
    assert "<b>" not in tooltip and "<img" not in tooltip and "<a " not in tooltip


def test_the_labels_never_read_text_as_html(picker: PlaylistPicker, account: FakeAccount) -> None:
    account.sign_in(name="<b>Fake</b>")

    assert picker.status_label.textFormat() is Qt.TextFormat.PlainText
    assert picker.placeholder.textFormat() is Qt.TextFormat.PlainText


def test_search_filters_without_caring_about_case(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(
        jobs,
        monkeypatch,
        lists,
        [playlist(1, "Morning Run"), playlist(2, "Focus Beats"), playlist(3, "Late Night Run")],
    )

    picker.search.setText("run")
    assert shown_names(picker) == ["Morning Run", "Late Night Run"]
    picker.search.setText("[")  # typed text is matched as text, not as a pattern
    assert shown_names(picker) == []
    picker.search.clear()
    assert len(shown_names(picker)) == 3


def test_down_from_search_moves_into_the_list(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1), playlist(2)])
    picker.open()
    jobs.jobs.clear()
    qtbot.waitUntil(lambda: picker.search.hasFocus())

    qtbot.keyClick(picker.search, Qt.Key.Key_Down)
    assert picker.list.hasFocus()
    qtbot.keyClick(picker.list, Qt.Key.Key_Down)
    assert picker.selected_playlist_id() == "fakeplaylist2"


def test_down_with_nothing_listed_stays_in_search(picker: PlaylistPicker, qtbot: QtBot) -> None:
    picker.open()
    qtbot.waitUntil(lambda: picker.search.hasFocus())

    qtbot.keyClick(picker.search, Qt.Key.Key_Down)
    assert picker.search.hasFocus()


def test_down_selects_the_first_match_when_nothing_is_selected(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "Morning Run"), playlist(2, "Focus Beats")])
    picker.search.setText("focus")  # filters the selected row away
    picker.list.setCurrentIndex(picker.list.model().index(-1, -1))
    picker.open()
    jobs.jobs.clear()
    qtbot.waitUntil(lambda: picker.search.hasFocus())

    qtbot.keyClick(picker.search, Qt.Key.Key_Down)
    assert picker.selected_playlist_id() == "fakeplaylist2"


def test_escape_hides_the_window(picker: PlaylistPicker, qtbot: QtBot) -> None:
    picker.open()
    qtbot.keyClick(picker, Qt.Key.Key_Escape)

    assert not picker.isVisible()


def test_other_keys_reach_the_window_as_usual(picker: PlaylistPicker, qtbot: QtBot) -> None:
    picker.open()
    qtbot.keyClick(picker, Qt.Key.Key_A)

    assert picker.isVisible()


def test_refresh_keeps_the_selection(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1), playlist(2), playlist(3)])
    picker.list.setCurrentIndex(picker.list.model().index(2, 0))

    picker.refresh_button.click()
    monkeypatch.setattr(
        "fairshuffle.ui.playlists.list_editable_playlists",
        lambda _client, _owner: [playlist(3), playlist(4)],
    )
    jobs.release()

    assert picker.selected_playlist_id() == "fakeplaylist3"


def test_a_refresh_that_drops_the_selected_playlist_selects_the_first(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1), playlist(2)])
    picker.list.setCurrentIndex(picker.list.model().index(1, 0))

    load(jobs, monkeypatch, lists, [playlist(1), playlist(3)])

    assert picker.selected_playlist_id() == "fakeplaylist1"


def test_a_failed_load_says_why(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreachable(_client: object, _owner: str) -> list[object]:
        raise SpotifyUnavailable("Couldn't reach Spotify (ConnectionError).")

    monkeypatch.setattr("fairshuffle.ui.playlists.list_editable_playlists", unreachable)
    lists.refresh()
    jobs.release()

    assert picker.status_label.text() == "Couldn't reach Spotify (ConnectionError)."
    assert picker.refresh_button.isEnabled()


def test_signing_out_empties_the_window(
    picker: PlaylistPicker,
    account: FakeAccount,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1)])
    account.sign_out()

    assert shown_names(picker) == []
    assert picker.status_label.text() == SIGNED_OUT


def test_a_long_list_uses_fixed_row_heights(picker: PlaylistPicker) -> None:
    assert picker.list.uniformItemSizes()
    option = QStyleOptionViewItem()
    delegate = picker.list.itemDelegate()
    assert delegate.sizeHint(option, picker.list.model().index(0, 0)).height() == ROW_HEIGHT


def test_a_long_name_is_drawn_cut_with_an_ellipsis(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    long_name = "The Extremely Long Playlist Name That Goes On " * 4
    load(jobs, monkeypatch, lists, [playlist(1, long_name, 73)])
    drawn: list[str] = []
    real_draw = QPainter.drawText

    def record(painter: QPainter, *args: object) -> None:
        drawn.append(str(args[-1]))
        real_draw(painter, *args)  # type: ignore[call-overload]

    monkeypatch.setattr(QPainter, "drawText", record)
    index = picker.list.model().index(0, 0)
    option = QStyleOptionViewItem()
    option.rect = picker.list.visualRect(index).adjusted(0, 0, 0, 0)
    option.rect.setWidth(300)
    option.rect.setHeight(ROW_HEIGHT)
    option.fontMetrics = QFontMetrics(picker.list.font())
    option.widget = picker.list
    image = QImage(320, ROW_HEIGHT, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    PlaylistRowDelegate().paint(painter, option, index)
    painter.end()

    name, count = drawn
    assert name.endswith("…") and len(name) < len(long_name)
    assert count == "73 items"
    assert index.data(Qt.ItemDataRole.ToolTipRole).startswith("<p>" + long_name)


def test_a_selected_row_is_drawn_without_a_widget_too(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "Gym Mix", None)])
    index = picker.list.model().index(0, 0)
    option = QStyleOptionViewItem()
    option.rect.setRect(0, 0, 300, ROW_HEIGHT)
    option.fontMetrics = QFontMetrics(picker.list.font())
    option.state |= option.state.State_Selected  # type: ignore[attr-defined]
    image = QImage(300, ROW_HEIGHT, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    PlaylistRowDelegate().paint(painter, option, index)  # no widget, no count: must not fail
    painter.end()


@pytest.mark.parametrize(
    ("selected", "scheme", "expected"),
    [
        (False, Qt.ColorScheme.Light, "black"),
        (True, Qt.ColorScheme.Light, "black"),
        (True, Qt.ColorScheme.Dark, "black"),
        (False, Qt.ColorScheme.Unknown, "black"),
        (True, Qt.ColorScheme.Unknown, "white"),  # high contrast fills the row
    ],
)
def test_a_selected_row_keeps_text_you_can_read(
    selected: bool, scheme: Qt.ColorScheme, expected: str
) -> None:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Text, QColor("black"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("white"))
    assert row_text_colour(palette, selected, scheme) == QColor(expected)


def test_the_selected_row_is_drawn_in_the_normal_text_colour_in_light_mode(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#239: the first playlist is selected as the list loads, and its text was white on white."""

    class LightMode:
        def colorScheme(self) -> Qt.ColorScheme:
            return Qt.ColorScheme.Light

    load(jobs, monkeypatch, lists, [playlist(1, "Gym Mix", 73)])
    pens: list[str] = []
    real_draw = QPainter.drawText

    def record(painter: QPainter, *args: object) -> None:
        pens.append(painter.pen().color().name())
        real_draw(painter, *args)  # type: ignore[call-overload]

    monkeypatch.setattr(QPainter, "drawText", record)
    monkeypatch.setattr(QGuiApplication, "styleHints", LightMode)
    option = QStyleOptionViewItem()
    option.rect.setRect(0, 0, 300, ROW_HEIGHT)
    option.palette.setColor(QPalette.ColorRole.Text, QColor("#111111"))
    option.palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    option.state |= option.state.State_Selected  # type: ignore[attr-defined]
    image = QImage(300, ROW_HEIGHT, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    PlaylistRowDelegate().paint(painter, option, picker.list.model().index(0, 0))
    painter.end()

    assert pens == ["#111111", "#111111"]


def test_the_window_can_be_grabbed(picker: PlaylistPicker) -> None:
    picker.show()
    assert not picker.grab().isNull()
    assert picker.list.indexAt(QPoint(5, 5)).row() in (-1, 0)


def showing_placeholder(picker: PlaylistPicker) -> bool:
    return picker.body.currentWidget() is picker.placeholder


def unreachable(_client: object, _owner: str) -> list[object]:
    raise SpotifyUnavailable("Couldn't reach Spotify (ConnectionError).")


def test_the_list_is_shown_while_there_are_rows(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1)])

    assert not showing_placeholder(picker)
    assert picker.placeholder.textFormat() is Qt.TextFormat.PlainText


def test_no_playlists_says_why_and_what_to_do(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [])

    assert showing_placeholder(picker)
    assert picker.placeholder.text() == EMPTY
    assert "own or collaborate on" in EMPTY and "Refresh" in EMPTY
    assert picker.status_label.text() == ""
    assert picker.refresh_button.isEnabled()


def test_a_first_load_that_fails_says_so_in_the_lists_place(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("fairshuffle.ui.playlists.list_editable_playlists", unreachable)
    lists.refresh()
    jobs.release()

    assert showing_placeholder(picker)
    assert picker.placeholder.text() == LOAD_FAILED
    assert picker.status_label.text() == "Couldn't reach Spotify (ConnectionError)."


def test_a_failed_refresh_keeps_the_last_list_and_says_it_is_old(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "Gym Mix")])
    monkeypatch.setattr("fairshuffle.ui.playlists.list_editable_playlists", unreachable)
    lists.refresh()
    jobs.release()

    assert not showing_placeholder(picker)
    assert shown_names(picker) == ["Gym Mix"]
    assert picker.status_label.text() == f"Couldn't reach Spotify (ConnectionError). {KEPT_LIST}"


def test_a_refresh_that_works_again_clears_the_error(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("fairshuffle.ui.playlists.list_editable_playlists", unreachable)
    lists.refresh()
    jobs.release()
    load(jobs, monkeypatch, lists, [playlist(1)])

    assert not showing_placeholder(picker)
    assert picker.status_label.text() == "1 playlist you can edit"


def test_a_search_with_no_match_says_so(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(1, "Gym Mix"), playlist(2, "Road Trip")])

    picker.search.setText("jazz")

    assert showing_placeholder(picker)
    assert picker.placeholder.text() == "No playlists match \u201cjazz\u201d."
    assert picker.status_label.text() == "Showing 0 of 2 playlists"
    picker.search.clear()
    assert not showing_placeholder(picker)
    assert picker.status_label.text() == "2 playlists you can edit"


def test_a_very_long_search_is_cut_in_the_no_match_line() -> None:
    text = no_match("x" * 500)

    assert len(text) == len("No playlists match \u201c\u201d.") + MAX_QUERY_SHOWN
    assert text.endswith("\u2026\u201d.")


def test_signing_out_shows_no_placeholder_over_the_sign_in_hint(
    picker: PlaylistPicker,
    account: FakeAccount,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [])
    account.sign_out()

    assert not showing_placeholder(picker)
    assert picker.status_label.text() == SIGNED_OUT


@pytest.mark.parametrize(
    ("count", "matching", "text"),
    [(1, 1, "Showing 1 of 1 playlist"), (1204, 12, "Showing 12 of 1,204 playlists")],
)
def test_the_search_summary_reads_naturally(count: int, matching: int, text: str) -> None:
    assert list_summary(count, matching) == text


def test_thousands_of_playlists_fill_the_list_and_search_narrows_it(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    many = [playlist(n, f"Mix {n:04}") for n in range(2000)]
    inserts: list[int] = []
    picker.model.rowsInserted.connect(lambda _parent, first, last: inserts.append(last - first + 1))

    load(jobs, monkeypatch, lists, many)

    assert inserts == [2000]  # one model update, not one per row
    assert picker.list.model().rowCount() == 2000
    assert picker.status_label.text() == "2,000 playlists you can edit"
    assert picker.selected_playlist_id() == "fakeplaylist0"
    picker.search.setText("mix 19")
    assert picker.list.model().rowCount() == 100  # Mix 1900 to Mix 1999
    assert picker.status_label.text() == "Showing 100 of 2,000 playlists"


def test_a_list_past_200_still_scrolls_to_its_last_row(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, monkeypatch, lists, [playlist(n) for n in range(250)])
    picker.show()
    last = picker.list.model().index(249, 0)

    picker.list.scrollTo(last)

    assert picker.list.visualRect(last).intersects(picker.list.viewport().rect())
