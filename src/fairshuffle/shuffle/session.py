"""True shuffle: the playlist playing in the user's own Spotify app carries on in a fair random
order, without the playlist changing (M6, P6-04). The user ticks True Shuffle in the tray menu
while listening as usual (Derek's ask, 2026-10-25).

Spotify's shuffle button picks its own order. FairShuffle instead deals a Fisher-Yates order
(engine.py), turns Spotify's shuffle off and hands the order to the Spotify app as a list of
songs to play (P6-01a: nothing is added to the user's library). The Spotify app then plays our
order on its own: Next and Previous follow it, and it carries on with FairShuffle closed to the
tray. The networking picture: FairShuffle builds the route (the order) and installs it once; the
Spotify app forwards along it on its own.

The song on now is never cut (V1-5, Derek's pick on 2026-12-20). Spotify starts a song list at
0 s whatever position_ms says (live test run 5, #160), so handing the list over mid song made
the song jump back to the start and then forward again. Instead start() deals the order, turns
Spotify's shuffle off and puts the first QUEUE_AHEAD songs of it in the user's queue, none of
which the song playing notices: Spotify's Up next and its Next button follow the fair order at
once (V1-23, Derek's ask on 2026-12-22). As each queued song comes on, top_up() adds the next
song of the order, so the queue always holds the next few fair songs and every song heard is
fair. Spotify adds one song per request and can't take songs out of the queue again, so only a
few are queued at a time. If another song comes on (the user picked one), it plays out: adopt().
If Spotify refuses to queue a song, the rest of the order goes over as a song list when the last
queued song ends: hand_over() (V1-5), timed by ui/true_shuffle.py. Once the whole order has
played, the playlist gets a fresh round. The networking picture: like a make-before-break
cutover, traffic keeps flowing on the old path while the new one is put in place ahead of it.

The picker's Play button (V1-19) is a fresh start with no song to protect, so there the fair
order begins with the first song: deal_fresh() deals the whole playlist and play_fresh() plays
it at once.

While True Shuffle is on, look() sorts what Spotify plays into what to do next: our order is on,
the song before the hand over is still playing out, the user started a playlist (the toggle
deals a fresh order for it, V1-6), or something else is on and there is nothing to do.

The playlist that was playing is only read. Local files and songs Spotify no longer has can't be
played through the Web API, so they are left out of the order, and the result says how many.
Spotify doesn't document how many songs one play takes, so a longer playlist plays a fair random
sample of MAX_SONGS; starting the playlist again deals a fresh sample.

Spotify says "The order of execution is not guaranteed when you use this API with other Player
API endpoints", so after the hand over the state is read back, and the commands are sent again
(a few times, with short waits) until Spotify reports shuffle off and our first song on.
Unticking does the same the other way: after "shuffle as it was, then play the playlist" the
shuffle setting is sent again until Spotify reports it (#161). Every step runs on a worker
thread.

Song URIs, playlist IDs and device names are the user's data: counts only in the log.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from random import Random

from fairshuffle.shuffle.engine import shuffled
from fairshuffle.shuffle.planner import writable_uris
from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient
from fairshuffle.spotify.errors import (
    NoActiveDevice,
    NotOwner,
    PlayerRefused,
    RateLimited,
    SpotifyError,
)
from fairshuffle.spotify.playlists import read_playlist_items

# Spotify doesn't document a limit. The live test on "Shuffle Test" (#117, run 4, 2026-12-18)
# started and skipped lists of up to 1,000 songs in about 1 s each; 1,000 was the largest tried.
MAX_SONGS = 1000
CHECKS = 4  # reads of the player state after the hand over
CHECK_WAITS = (0.5, 1.0, 2.0)  # seconds waited around those reads (the last one repeats)
# The list is sent this long before the song ends, so it lands about as the song would have
# ended: a command takes a few hundred ms to reach the Spotify app.
PLAY_LEAD_MS = 300
# hand_over() plays only when the song has at most this long left; otherwise it is too early.
HAND_OVER_WINDOW_MS = 6_000
# Songs of the fair order kept waiting in Spotify's queue (V1-23): queued at once when True
# Shuffle deals, then topped back up as each one comes on. One request each, and Spotify can't
# take them out again, so they stay queued if the user unticks or switches playlist: only a few.
QUEUE_AHEAD = 10

log = logging.getLogger(__name__)


class NothingToPlay(SpotifyError):
    """True Shuffle has nothing to deal: nothing of the user's own is playing, or it has no song
    the Web API can play. The message says which; playlist_id is the playlist it was about, if
    any, so the toggle doesn't try the same one again and again."""

    def __init__(self, message: str, playlist_id: str | None = None) -> None:
        super().__init__(message)
        self.playlist_id = playlist_id


NOT_A_PLAYLIST = "Play one of your playlists in Spotify first, then turn on True Shuffle."
NOT_YOURS = (
    "True Shuffle works on playlists you made or collaborate on. Spotify doesn't let apps read "
    "the songs of other playlists."
)
ONLY_LOCAL = (
    "This playlist has no songs FairShuffle can play. Local files can't be played this way."
)


NO_SONGS = "This playlist has no songs yet."


@dataclass(frozen=True)
class Session:
    """A true shuffle for one playlist. Until handed_over it waits for the song on to end."""

    source_id: str = field(repr=False)  # the playlist that was playing when it started
    order: tuple[str, ...] = field(repr=False)  # the songs of the order not queued yet
    original: tuple[str | None, ...] = field(repr=False)  # the source playlist's items, in order
    skipped: int  # local files and unavailable songs left out of the order
    left_for_later: int  # playable songs past MAX_SONGS, not in this round
    shuffle_was_on: bool  # Spotify's own shuffle before True Shuffle, put back by stop()
    device_id: str | None = field(repr=False)
    waiting_on: str | None = field(default=None, repr=False)  # the song playing out first
    queued: tuple[str, ...] = field(default=(), repr=False)  # in Spotify's queue, not yet heard
    queue_stopped: bool = False  # Spotify refused a song for its queue: the rest is handed over
    refilled: bool = False  # filled again after a Clear queue, and none of those has come on yet
    handed_over: bool = False  # Spotify plays our order now, as a song list
    confirmed: bool = False  # Spotify reported our order playing right after the hand over

    @property
    def hands_over(self) -> bool:
        """Whether the songs not queued go over as a song list once the queued ones have played:
        only after Spotify refused to queue one (V1-5's hand over, kept as the fallback)."""
        return self.queue_stopped and bool(self.order) and not self.handed_over

    @property
    def wants_more(self) -> bool:
        """Whether Spotify's queue has room for more of the order."""
        return (
            not self.handed_over
            and not self.queue_stopped
            and bool(self.order)
            and len(self.queued) < QUEUE_AHEAD
        )

    @property
    def played_out(self) -> bool:
        """Every song of the order has been queued and has come on: once the last one ends, the
        round is over."""
        return not self.handed_over and not self.order and not self.queued


class Seen(Enum):
    """What Spotify plays, as far as True Shuffle cares (look())."""

    OURS = auto()  # our order is playing
    PLAYING_OUT = auto()  # the song we last saw is still on, before any hand over
    SONG_CHANGED = auto()  # before any hand over, another song of the playlist came on
    NEW_PLAYLIST = auto()  # a playlist is playing that isn't (or no longer is) ours
    OTHER = auto()  # nothing, or something that isn't a playlist: nothing to do


@dataclass(frozen=True)
class Look:
    seen: Seen
    song: str | None = field(default=None, repr=False)  # the song on, for SONG_CHANGED
    ms_left: int | None = None  # how long the song on has left while it plays; else None
    playlist_id: str | None = field(default=None, repr=False)  # for NEW_PLAYLIST


def start(
    client: SpotifyClient,
    rng: Random | None = None,
    previous: Session | None = None,
    still_wanted: Callable[[], bool] = lambda: True,
) -> Session:
    """Deal a fair order for the playlist playing now and queue its first songs (top_up()).

    The song on now keeps playing, untouched: it is left out of the order, Spotify's shuffle is
    turned off (so a song from outside our queue is the playlist's own next one) and the first
    QUEUE_AHEAD songs of the order go in Spotify's queue. previous is the session this one follows
    when the user starts another playlist while True Shuffle is on: Spotify's shuffle setting from
    before True Shuffle carries over, so unticking still puts it back. Raises NoActiveDevice,
    DeviceRestricted, PremiumRequired, NothingToPlay or another SpotifyError, all before any
    command, so a failure leaves playback as it was. A refused queue add doesn't fail the start:
    the session then hands over (hands_over). still_wanted is asked before each command, so
    nothing is sent once the user has turned True Shuffle off meanwhile.
    """
    device = player.controllable_device(client)  # first, so a closed app costs nothing
    state = player.playback_state(client)
    source_id = _source_playlist(state)
    try:
        items = read_playlist_items(client, source_id)
    except NotOwner:
        raise NothingToPlay(NOT_YOURS, source_id) from None
    playable = writable_uris(items)
    if not playable:
        raise NothingToPlay(ONLY_LOCAL, source_id)
    current = _song(state)
    order = _deal(playable, current, rng)[:MAX_SONGS]
    shuffle_on = state.shuffle if state is not None else False
    session = Session(
        source_id=source_id,
        order=tuple(order),
        original=tuple(item.uri for item in items),
        skipped=len(items) - len(playable),
        left_for_later=len(playable) - (1 if current in playable else 0) - len(order),
        shuffle_was_on=previous.shuffle_was_on if previous is not None else shuffle_on,
        device_id=device.id,
        waiting_on=current,
    )
    if not order:  # the song on is the playlist's only song: it simply plays on
        return replace(session, handed_over=True, confirmed=True)
    if shuffle_on and still_wanted():
        player.set_shuffle(client, False, device.id)
    session = top_up(client, session, still_wanted=still_wanted)
    log.info(
        "True shuffle dealt: %d songs after the one on (%d queued now), %d left out, %d for later",
        len(order),
        len(session.queued),
        session.skipped,
        session.left_for_later,
    )
    return session


def deal_fresh(
    client: SpotifyClient,
    playlist_id: str,
    rng: Random | None = None,
    previous: Session | None = None,
) -> Session:
    """Deal a fair order for a whole playlist that isn't playing yet, for play_fresh(). Only reads,
    so NothingToPlay or another SpotifyError leaves playback as it was. previous is the session
    this one follows, whose record of Spotify's own shuffle setting carries over."""
    try:
        items = read_playlist_items(client, playlist_id)
    except NotOwner:
        raise NothingToPlay(NOT_YOURS, playlist_id) from None
    playable = writable_uris(items)
    if not playable:
        raise NothingToPlay(ONLY_LOCAL if items else NO_SONGS, playlist_id)
    order = _deal(playable, None, rng)[:MAX_SONGS]
    return Session(
        source_id=playlist_id,
        order=tuple(order),
        original=tuple(item.uri for item in items),
        skipped=len(items) - len(playable),
        left_for_later=len(playable) - len(order),
        shuffle_was_on=previous.shuffle_was_on if previous is not None else False,
        device_id=None,
    )


def play_fresh(
    client: SpotifyClient,
    session: Session,
    device_id: str | None,
    sleep: Callable[[float], None] = time.sleep,
    keep_shuffle_record: bool = False,
    waits: Sequence[float] = CHECK_WAITS,
) -> Session:
    """Play a session from deal_fresh() on a device now, from its first song, and read back until
    Spotify agrees. keep_shuffle_record says shuffle_was_on already holds the setting from before
    True Shuffle. NoActiveDevice when the device isn't taking commands yet: nothing has played, so
    it is safe to call again."""
    state = player.playback_state(client)
    was_on = state is not None and state.shuffle
    if not keep_shuffle_record:
        session = replace(session, shuffle_was_on=was_on)
    session = replace(session, device_id=device_id)
    shuffle_off(client, state, device_id)
    landed = _play_and_confirm(client, session, sleep, waits=waits)
    log.info("True shuffle played fresh: %d songs, confirmed %s", len(session.order), landed)
    return replace(session, handed_over=True, confirmed=landed)


def shuffle_off(
    client: SpotifyClient, state: player.PlaybackState | None, device_id: str | None
) -> None:
    """Turn Spotify's shuffle off before a play, unless it is known to be off. Best effort: an
    idle device may refuse it until something plays, and the read-back after the play sends it
    again."""
    if state is not None and not state.shuffle:
        return
    with contextlib.suppress(NoActiveDevice, PlayerRefused):
        player.set_shuffle(client, False, device_id)


def top_up(
    client: SpotifyClient,
    session: Session,
    check_queue: bool = False,
    still_wanted: Callable[[], bool] = lambda: True,
) -> Session:
    """Fill Spotify's queue back up to QUEUE_AHEAD songs of the order, in order (V1-23).

    check_queue first reads Spotify's queue to settle what the song on means (_still_queued()):
    reached through the queue (it and any skipped before it are done), picked in the playlist
    (its queued copy is still there) or the queue cleared in Spotify. Songs are only ever
    forgotten on that evidence, never for being missing from Spotify's short list, since a song
    forgotten while still queued would be replaced by one more. A refusal stops the queueing
    for good and the rest is handed over after the last queued song (hands_over); a 429 only stops
    it for now, so the next look tries again. still_wanted is asked before each song: once the user
    has turned True Shuffle off, or played something else from the picker, nothing more goes in the
    queue, since Spotify can't take it out again.
    """
    queued = list(session.queued)
    refilled = session.refilled and session.waiting_on not in queued
    if check_queue and queued:
        still, cleared = _still_queued(client, session)
        if cleared and refilled:
            still = session.queued  # see _still_queued(): a second refill could snowball
        refilled = refilled or cleared
        queued = list(still)
        if len(queued) < len(session.queued):
            log.info(
                "Spotify's queue no longer holds %d of the songs queued",
                len(session.queued) - len(queued),
            )
    session = replace(session, queued=tuple(queued), refilled=refilled)
    if not session.wants_more:
        return session
    added: list[str] = []
    stopped = False
    for song in session.order[: QUEUE_AHEAD - len(queued)]:
        if not still_wanted():
            break
        try:
            player.add_to_queue(client, song, session.device_id)
        except RateLimited:
            log.info("Spotify asked FairShuffle to slow down; %d queued for now", len(added))
            break
        except SpotifyError as error:
            log.warning(
                "Spotify didn't take a song for its queue (%s); %d queued",
                type(error).__name__,
                len(added),
            )
            stopped = True
            break
        added.append(song)
    return replace(
        session,
        order=session.order[len(added) :],
        queued=(*queued, *added),
        queue_stopped=stopped,
    )


def _still_queued(client: SpotifyClient, session: Session) -> tuple[tuple[str, ...], bool]:
    """Which of session.queued are still in Spotify's queue, now that session.waiting_on is on,
    and whether that is because the user pressed Clear queue in Spotify.

    Spotify lists what plays next, its queue first, about 20 songs in all, and every song we
    queue is a song of the playlist too, so a song missing from the list may still be queued.
    The list is only used to tell apart what the song on can mean:
    - none of ours is listed and the list is the playlist's own songs in their order: the queue
      was cleared. A block of 20 or more of the playlist's songs that the user queued ahead of
      ours looks the same, so top_up() trusts this only once until one of its new songs comes
      on: a mistake then costs 10 songs too many, once, and they still play in a fair order;
    - the song on is one of ours, the next of ours is listed and no copy of the song on comes
      before it: it came through the queue, so it and any of ours before it (skipped) are done.
      For the last of ours, no copy of it listed says the same;
    - anything less clear keeps every song (one the user picked in the playlist leaves its
      queued copy). A song forgotten while still queued would be replaced by one more that
      can't come out again; one kept too many only leaves the queue a song short for a while.
    When the list can't be read, only the next of ours coming on is taken as heard
    (_heard_through()). Two Clear queues in a row before a refilled song comes on leave the queue
    empty until one of the remembered songs plays (a stall, not growth), as does a Clear queue
    that Spotify lists wrapped round to the playlist's start.
    """
    queued = session.queued
    song = session.waiting_on
    try:
        listed = player.queue(client)
    except SpotifyError:
        return tuple(_heard_through(queued, song)), False
    uris = [entry.uri for entry in listed.upcoming]
    if not any(uri in queued for uri in uris) and _playlist_run(uris, session.original):
        return (), True
    if song not in queued:
        return queued, False
    later = queued[queued.index(song) + 1 :]
    copy = uris.index(song) if song in uris else None
    if not later:  # the last of ours: only a queued copy of it says it was picked
        return (queued if copy is not None else ()), False
    following = uris.index(later[0]) if later[0] in uris else None
    if following is not None and (copy is None or copy > following):
        return later, False
    return queued, False


def _playlist_run(uris: Sequence[str | None], original: Sequence[str | None]) -> bool:
    """Whether the list is the playlist's own songs one after another, as Spotify lists them
    with its queue empty (shuffle is off while True Shuffle is on). An empty list counts."""
    if not uris:
        return True
    playlist = list(original)
    for start, entry in enumerate(playlist):
        if entry == uris[0] and playlist[start : start + len(uris)] == list(uris):
            return True
    return False


def _heard_through(queued: Sequence[str], song: str | None) -> list[str]:
    """Without Spotify's queue to go by: only the next of ours coming on counts as reached through
    the queue. Any other song keeps them all, since forgetting one still queued would queue one
    more that can't come out again; at worst the queue runs short until the list can be read."""
    if queued and song == queued[0]:
        return list(queued[1:])
    return list(queued)


def look(state: player.PlaybackState | None, session: Session | None) -> Look:
    """What True Shuffle should do about what Spotify plays now."""
    playlist_id = _playlist_id(state)
    if state is not None and session is not None:
        if session.handed_over and is_ours(state, session):
            return Look(Seen.OURS)
        if not session.handed_over and playlist_id == session.source_id:
            song = _song(state)
            if song == session.waiting_on:
                # Only a hand over needs the time left, and only once nothing is queued.
                hand_over_next = session.hands_over and not session.queued
                ms_left = _ms_left(state) if hand_over_next else None
                return Look(Seen.PLAYING_OUT, song=song, ms_left=ms_left)
            return Look(Seen.SONG_CHANGED, song=song, ms_left=_ms_left(state))
    if playlist_id is not None:
        return Look(Seen.NEW_PLAYLIST, playlist_id=playlist_id)
    return Look(Seen.OTHER)


def adopt(session: Session, song: str | None) -> Session:
    """Another song came on, and it plays out now. A queued song coming on may be Spotify
    working through its queue (then it, and any skipped before it, are done) or the user
    picking that same song in the playlist (then it is still queued). Only Spotify's queue can
    say which, so the queued songs stay until top_up(check_queue=True) reads it. Any other song
    (the user picked it) is taken out of the order, one copy, so it doesn't come round again
    this time."""
    queued, order = list(session.queued), list(session.order)
    if song in queued:
        pass  # sorted out by the next top up, which reads Spotify's queue
    elif song in order:
        order.remove(song)
    return replace(session, order=tuple(order), queued=tuple(queued), waiting_on=song)


def hand_over(
    client: SpotifyClient,
    session: Session,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    still_wanted: Callable[[], bool] = lambda: True,
) -> Session | Look:
    """Send our order just as the song on ends, then read back until Spotify agrees.

    Reads the player first. If the song is still playing out with HAND_OVER_WINDOW_MS or less
    left, it waits until PLAY_LEAD_MS before the end and plays our order from its first song,
    then returns the session, handed over. Otherwise it changes nothing and returns what it saw,
    so the caller can wait again, adopt the new song or follow a new playlist. still_wanted is
    asked once more right before the play: the user may untick True Shuffle while it waits.
    """
    asked = clock()
    state = player.playback_state(client)
    seen = look(state, session)
    if seen.seen is not Seen.PLAYING_OUT or seen.ms_left is None:
        return seen
    if seen.ms_left > HAND_OVER_WINDOW_MS:
        return seen
    device_id = state.device.id if state is not None and state.device is not None else None
    session = replace(session, device_id=device_id or session.device_id)
    if not still_wanted():
        return Look(Seen.OTHER)
    if state is not None and state.shuffle:  # turned back on meanwhile: off, well before the play
        player.set_shuffle(client, False, session.device_id)
    wait_ms = seen.ms_left - PLAY_LEAD_MS - (clock() - asked) * 1000
    if wait_ms > 0:
        sleep(wait_ms / 1000)
    if not still_wanted():
        return Look(Seen.OTHER)
    try:
        landed = _play_and_confirm(client, session, sleep, still_wanted)
    except SpotifyError:
        if still_wanted():  # once unticked, stop() puts the shuffle back itself
            _put_shuffle_back(client, session)
        raise
    log.info("True shuffle handed over: %d songs, confirmed %s", len(session.order), landed)
    return replace(session, handed_over=True, confirmed=landed)


def is_ours(state: player.PlaybackState | None, session: Session) -> bool:
    """Whether Spotify is playing our order. A song list has no context in Spotify's player
    state, so: no context, and the song on is one of ours."""
    if state is None or state.context_uri is not None or state.item is None:
        return False
    return state.item.uri in session.order


def stop(
    client: SpotifyClient,
    session: Session,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Go back to normal play: Spotify's shuffle as it was, and the source playlist carrying on
    from the song that is on now, at the same point. Before the hand over the playlist is still
    on, so only the shuffle setting goes back. Returns False, and changes nothing, when the user
    has already moved on to something else in Spotify, since the toggle shouldn't take that away
    from them.
    """
    state = player.playback_state(client)
    if not session.handed_over:
        if state is None or _playlist_id(state) != session.source_id:
            log.info("True shuffle turned off after playback had moved on; nothing to change")
            return False
        device_id = session.device_id if state.device is None else state.device.id
        if state.shuffle != session.shuffle_was_on:
            player.set_shuffle(client, session.shuffle_was_on, device_id)
        log.info("True shuffle off before its hand over; shuffle as it was")
        return True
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


def _song(state: player.PlaybackState | None) -> str | None:
    return state.item.uri if state is not None and state.item is not None else None


def _ms_left(state: player.PlaybackState) -> int | None:
    """How long the song on has left, while it plays. None when paused or unknown."""
    if not state.is_playing or state.item is None or state.progress_ms is None:
        return None
    duration = state.item.duration_ms
    if duration is None:
        return None
    return max(0, duration - state.progress_ms)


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
        if state is not None and _playlist_id(state) == session.source_id:
            if state.shuffle == session.shuffle_was_on:
                return
            player.set_shuffle(client, session.shuffle_was_on, device_id)
        if check < CHECKS - 1:
            sleep(CHECK_WAITS[min(check, len(CHECK_WAITS) - 1)])
    log.warning("Spotify didn't confirm its shuffle setting after True Shuffle was turned off")


def _playlist_id(state: player.PlaybackState | None) -> str | None:
    """The ID of the playlist playing now, or None when no playlist is playing."""
    context = state.context_uri if state is not None else None
    kind, _, playlist_id = (context or "").rpartition(":")
    if kind != "spotify:playlist" or not playlist_id:
        return None
    return playlist_id


def _source_playlist(state: player.PlaybackState | None) -> str:
    """The ID of the playlist playing now, or NothingToPlay when no playlist is playing."""
    playlist_id = _playlist_id(state)
    if playlist_id is None:
        raise NothingToPlay(NOT_A_PLAYLIST)
    return playlist_id


def _deal(playable: Sequence[str], current: str | None, rng: Random | None) -> list[str]:
    """The rest of the playlist in a fair random order. The song on now plays out first, so one
    copy of it is left out (a song listed twice still comes round once more).

    Any first MAX_SONGS of a Fisher-Yates order are themselves a fair random sample, so cutting
    the list short keeps it fair.
    """
    rest = list(playable)
    if current is not None and current in rest:
        rest.remove(current)
    return shuffled(rest, rng)


def _play_and_confirm(
    client: SpotifyClient,
    session: Session,
    sleep: Callable[[float], None],
    still_wanted: Callable[[], bool] = lambda: True,
    waits: Sequence[float] = CHECK_WAITS,
) -> bool:
    """Play our song list from its first song, then read back until Spotify agrees: shuffle
    off and our first song on. Each read waits a moment first, so a read that still shows the
    song from before (Spotify's reads lag a command) seldom makes the play go again. Nothing
    is sent again once the user has unticked True Shuffle."""
    device_id = session.device_id
    songs = list(session.order)
    player.play(client, uris=songs, device_id=device_id)
    for check in range(CHECKS):
        sleep(waits[min(check, len(waits) - 1)])
        state = player.playback_state(client)
        if state is not None and _first_song_on(state, session):
            return True
        if check == CHECKS - 1 or not still_wanted():
            break
        # Shuffle still on, the play not landed, or it landed while Spotify's shuffle was on
        # and so started on Spotify's pick of song: send what is missing, from the top.
        if state is not None and state.shuffle:
            player.set_shuffle(client, False, device_id)
            if not still_wanted():
                break
        player.play(client, uris=songs, device_id=device_id)
    log.warning("Spotify didn't confirm the true shuffle order in time")
    return False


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
