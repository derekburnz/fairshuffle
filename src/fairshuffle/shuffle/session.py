"""True shuffle: the playlist playing in the user's own Spotify app carries on in a fair random
order, without the playlist changing (M6, P6-04). The user ticks True Shuffle in the tray menu
while listening as usual (Derek's ask, 2026-10-25).

Spotify's shuffle button picks its own order. FairShuffle instead deals a Fisher-Yates order
(engine.py), turns Spotify's shuffle off and hands the order to the Spotify app as a list of
songs to play (P6-01a: nothing is added to the user's library). The Spotify app then plays our
order on its own: Next and Previous follow it, and it carries on with FairShuffle closed to the
tray. The networking picture: FairShuffle builds the route (the order) and installs it once; the
Spotify app forwards along it on its own.

The playlist that was playing is only read. Local files and songs Spotify no longer has can't be
played through the Web API, so they are left out of the order, and the result says how many.
Spotify doesn't document how many songs one play takes, so a longer playlist plays the song on
now plus a fair random sample of the rest, MAX_SONGS in all; ticking True Shuffle again deals a
fresh sample.

The player is read twice: once to find the playlist, then again after the playlist's songs are
read, right before the order is dealt. Reading a long playlist takes a moment, and in the live
test (#117, run 4) the song that was on had changed by then, so the order started on the wrong
song from 0 s. The second read decides the song that carries on and the point in it.

Spotify says "The order of execution is not guaranteed when you use this API with other Player
API endpoints", so after "shuffle off, then play" the state is read back, and the commands are
sent again (a few times, with short waits) until Spotify reports shuffle off and our first song
on. Unticking does the same the other way: after "shuffle as it was, then play the playlist" the
shuffle setting is sent again until Spotify reports it (#161). Every step runs on a worker
thread.

Song URIs, playlist IDs and device names are the user's data: counts only in the log.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from random import Random

from fairshuffle.shuffle.engine import shuffled
from fairshuffle.shuffle.planner import writable_uris
from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient
from fairshuffle.spotify.errors import NotOwner, SpotifyError
from fairshuffle.spotify.playlists import read_playlist_items

# Spotify doesn't document a limit. The live test on "Shuffle Test" (#117, run 4, 2026-12-18)
# started and skipped lists of up to 1,000 songs in about 1 s each; 1,000 was the largest tried.
MAX_SONGS = 1000
CHECKS = 4  # reads of the player state after "shuffle off, then play"
CHECK_WAITS = (0.5, 1.0, 2.0)  # seconds between them
SAME_POINT_SLACK_MS = 3_000  # closer than this to where the song was counts as the same point

log = logging.getLogger(__name__)


class NothingToPlay(SpotifyError):
    """True Shuffle can't start: nothing of the user's own is playing, or it has no song the Web
    API can play. The message says which."""


NOT_A_PLAYLIST = "Play one of your playlists in Spotify first, then turn on True Shuffle."
NOT_YOURS = (
    "True Shuffle works on playlists you made or collaborate on. Spotify doesn't let apps read "
    "the songs of other playlists."
)
ONLY_LOCAL = (
    "This playlist has no songs FairShuffle can play. Local files can't be played this way."
)


@dataclass(frozen=True)
class Session:
    """A true shuffle that is playing, as start() left it. stop() needs it to go back."""

    source_id: str = field(repr=False)  # the playlist that was playing when it started
    order: tuple[str, ...] = field(repr=False)  # the songs handed to Spotify, in play order
    original: tuple[str | None, ...] = field(repr=False)  # the source playlist's items, in order
    skipped: int  # local files and unavailable songs left out of the order
    left_for_later: int  # playable songs past MAX_SONGS, not in this round
    shuffle_was_on: bool  # Spotify's own shuffle before, put back by stop()
    device_id: str | None = field(repr=False)
    confirmed: bool  # Spotify reported our order playing before start() returned


def start(
    client: SpotifyClient,
    rng: Random | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Session:
    """Deal a fair order for the playlist playing now and carry on in that order in Spotify.

    The song on now stays on, at the same point, and the rest of the playlist follows in a
    Fisher-Yates order. Raises NoActiveDevice, DeviceRestricted, PremiumRequired, NothingToPlay
    or another SpotifyError. A failure before the play leaves playback as it was; one during the
    play puts Spotify's shuffle setting back as the user had it.
    """
    device = player.controllable_device(client)  # first, so a closed app costs nothing
    state = player.playback_state(client)
    source_id = _source_playlist(state)
    try:
        items = read_playlist_items(client, source_id)
    except NotOwner:
        raise NothingToPlay(NOT_YOURS) from None
    playable = writable_uris(items)
    if not playable:
        raise NothingToPlay(ONLY_LOCAL)
    state = _read_again(client, state)
    current = state.item.uri if state is not None and state.item is not None else None
    order = _deal(playable, current, rng)[:MAX_SONGS]
    keep_ms = state.progress_ms if state is not None and order[0] == current else None
    session = Session(
        source_id=source_id,
        order=tuple(order),
        original=tuple(item.uri for item in items),
        skipped=len(items) - len(playable),
        left_for_later=len(playable) - len(order),
        shuffle_was_on=state.shuffle if state is not None else False,
        device_id=device.id,
        confirmed=False,
    )
    try:
        landed = _play_and_confirm(client, session, keep_ms, sleep)
    except SpotifyError:
        _put_shuffle_back(client, session)
        raise
    confirmed = landed is not None
    if landed is not None and keep_ms is not None:
        _same_point(client, landed, keep_ms, device.id, sleep)
    if state is not None and not state.is_playing:
        player.pause(client, device.id)  # ticked while paused: ready to go, but not playing yet
    log.info(
        "True shuffle started: %d songs, %d left out, %d for later, confirmed %s",
        len(order),
        session.skipped,
        session.left_for_later,
        confirmed,
    )
    return replace(session, confirmed=confirmed)


def is_ours(state: player.PlaybackState | None, session: Session) -> bool:
    """Whether Spotify is still playing our order. A song list has no context in Spotify's
    player state, so: no context, and the song on is one of ours."""
    if state is None or state.context_uri is not None or state.item is None:
        return False
    return state.item.uri in session.order


def stop(
    client: SpotifyClient,
    session: Session,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Go back to normal play: Spotify's shuffle as it was, and the source playlist carrying on
    from the song that is on now, at the same point. Returns False, and changes nothing, when
    the user has already moved on to something else in Spotify, since the toggle shouldn't take
    that away from them.
    """
    state = player.playback_state(client)
    if state is None or not is_ours(state, session):
        log.info("True shuffle turned off after playback had moved on; nothing to change")
        return False
    current = state.item.uri if state.item is not None else None
    offset = session.original.index(current) if current in session.original else 0
    device_id = session.device_id if state.device is None else state.device.id
    player.set_shuffle(client, session.shuffle_was_on, device_id)
    player.play(
        client,
        context_uri=f"spotify:playlist:{session.source_id}",
        offset=offset,
        position_ms=state.progress_ms if current in session.original else None,
        device_id=device_id,
    )
    _shuffle_as_it_was(client, session, device_id, sleep)
    if not state.is_playing:
        player.pause(client, device_id)
    log.info("True shuffle off; back to the playlist")
    return True


def _read_again(
    client: SpotifyClient, first: player.PlaybackState | None
) -> player.PlaybackState | None:
    """The player read again, right before the order is dealt (#160). The newer read wins while
    the same playlist is still on; if Spotify moved on to something else meanwhile, the first
    read stands, since the playlist's songs were read for it. Logs both reads by what changed
    only: no songs."""
    second = player.playback_state(client)
    if first is None or second is None or second.context_uri != first.context_uri:
        log.info("Player read again before dealing: playlist changed or gone; first read kept")
        return first
    same = first.item is not None and second.item is not None and first.item.uri == second.item.uri
    log.info(
        "Player read again before dealing: same song %s, %s s then %s s in",
        "yes" if same else "no",
        _seconds(first.progress_ms),
        _seconds(second.progress_ms),
    )
    return second


def _seconds(progress_ms: int | None) -> str:
    return "?" if progress_ms is None else f"{progress_ms / 1000:.0f}"


def _shuffle_as_it_was(
    client: SpotifyClient,
    session: Session,
    device_id: str | None,
    sleep: Callable[[float], None],
) -> None:
    """After "shuffle as it was, then play the playlist", read back until Spotify agrees. The
    play can land after the shuffle command and reset it (#161), so the shuffle is sent again;
    the play is not, since the playlist is already on and sending it again would restart the
    song."""
    for check in range(CHECKS):
        state = player.playback_state(client)
        if state is not None and _playing_source(state, session):
            if state.shuffle == session.shuffle_was_on:
                return
            player.set_shuffle(client, session.shuffle_was_on, device_id)
        if check < CHECKS - 1:
            sleep(CHECK_WAITS[min(check, len(CHECK_WAITS) - 1)])
    log.warning("Spotify didn't confirm its shuffle setting after True Shuffle was turned off")


def _playing_source(state: player.PlaybackState, session: Session) -> bool:
    """Whether the playlist True Shuffle came from is the context playing."""
    return state.context_uri == f"spotify:playlist:{session.source_id}"


def _source_playlist(state: player.PlaybackState | None) -> str:
    """The ID of the playlist playing now, or NothingToPlay when no playlist is playing."""
    context = state.context_uri if state is not None else None
    kind, _, playlist_id = (context or "").rpartition(":")
    if kind != "spotify:playlist" or not playlist_id:
        raise NothingToPlay(NOT_A_PLAYLIST)
    return playlist_id


def _deal(playable: Sequence[str], current: str | None, rng: Random | None) -> list[str]:
    """The song on now first, so the music doesn't jump, then the rest in a fair random order.

    Any first MAX_SONGS of a Fisher-Yates order are themselves a fair random sample, so cutting
    the list short keeps it fair.
    """
    if current is None or current not in playable:
        return shuffled(playable, rng)
    rest = list(playable)
    rest.remove(current)  # one copy: a song listed twice still plays twice
    return [current, *shuffled(rest, rng)]


def _play_and_confirm(
    client: SpotifyClient,
    session: Session,
    position_ms: int | None,
    sleep: Callable[[float], None],
) -> player.PlaybackState | None:
    """Shuffle off, play our song list (at position_ms into the first song, so the song on now
    carries on where it was), then read back until Spotify agrees. Returns the state that
    agreed, or None if Spotify didn't in time."""
    device_id = session.device_id
    songs = list(session.order)
    player.set_shuffle(client, False, device_id)
    player.play(client, uris=songs, position_ms=position_ms, device_id=device_id)
    for check in range(CHECKS):
        state = player.playback_state(client)
        if state is not None and _first_song_on(state, session):
            return state
        if check == CHECKS - 1:
            break
        sleep(CHECK_WAITS[min(check, len(CHECK_WAITS) - 1)])
        # Shuffle still on, the play not landed, or it landed before the shuffle-off and so
        # started on Spotify's pick of song: send what is missing and start from the top again.
        if state is not None and state.shuffle:
            player.set_shuffle(client, False, device_id)
        player.play(client, uris=songs, position_ms=position_ms, device_id=device_id)
    log.warning("Spotify didn't confirm the true shuffle order in time")
    return None


def _same_point(
    client: SpotifyClient,
    landed: player.PlaybackState,
    keep_ms: int,
    device_id: str | None,
    sleep: Callable[[float], None],
) -> None:
    """Spotify can start a song list at 0 s whatever position_ms said (live test run 5, #160),
    so if the song that carried on is well short of where it was, jump back to that point, then
    read back until Spotify reports it (run 6: the first read after the seek still said 0 s)."""
    if _near(landed.progress_ms, keep_ms):
        return
    log.info(
        "Spotify started the song at %s s, not %s s: seeking",
        _seconds(landed.progress_ms),
        _seconds(keep_ms),
    )
    player.seek(client, keep_ms, device_id)
    for check in range(CHECKS):
        state = player.playback_state(client)
        if state is not None and _near(state.progress_ms, keep_ms):
            return
        if check < CHECKS - 1:
            sleep(CHECK_WAITS[min(check, len(CHECK_WAITS) - 1)])
    log.warning("Spotify didn't confirm the seek in time")


def _near(progress_ms: int | None, keep_ms: int) -> bool:
    return progress_ms is not None and progress_ms + SAME_POINT_SLACK_MS >= keep_ms


def _put_shuffle_back(client: SpotifyClient, session: Session) -> None:
    """Best effort after a failed play: the user's own shuffle setting as it was."""
    if not session.shuffle_was_on:
        return
    try:
        player.set_shuffle(client, True, session.device_id)
    except SpotifyError:
        log.warning("Spotify's shuffle couldn't be put back after a failed start")


def _first_song_on(state: player.PlaybackState, session: Session) -> bool:
    playing = state.item.uri if state.item is not None else None
    return not state.shuffle and state.context_uri is None and playing == session.order[0]
