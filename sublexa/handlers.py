"""Alexa request handlers: what the skill says and plays for each request."""

import logging
from xml.sax.saxutils import escape

from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_core.utils import is_intent_name, is_request_type
from ask_sdk_model.interfaces.audioplayer import (
    AudioItem, PlayBehavior, PlayDirective, StopDirective, Stream,
)

from . import routing
from .library import Library, NotFound
from .playqueue import QueueStore, Track

log = logging.getLogger(__name__)

SEARCH_INTENT = "AMAZON.SearchAction<object@MusicCreativeWork>"
PLAYLIST_INTENT = "AMAZON.PlaybackAction<object@MusicPlaylist>"
WHAT_NEXT = "What would you like to hear?"
HELP = ("You can say things like: play Killswitch Engage, play the album Master of Puppets, "
        "play some jazz music, play my favorites, or start the road trip playlist. ")

# Requests Alexa sends about playback rather than about something the user said.
# Their responses may only carry AudioPlayer directives: no speech, no cards.
SILENT_PREFIXES = ("AudioPlayer.", "PlaybackController.", "System.")


def _device_id(handler_input) -> str:
    return handler_input.request_envelope.context.system.device.device_id


def _context_track(handler_input) -> Track | None:
    """The track the Echo is playing or last played, from the request context."""
    player = handler_input.request_envelope.context.audio_player
    return Track.parse(player.token if player else None)


def _context_offset(handler_input) -> int:
    player = handler_input.request_envelope.context.audio_player
    return (player.offset_in_milliseconds or 0) if player else 0


def _slots(handler_input) -> dict[str, str | None]:
    slots = handler_input.request_envelope.request.intent.slots or {}
    return {name: slot.value for name, slot in slots.items()}


def build_skill(library: Library, store: QueueStore, skill_id: str | None = None):
    sb = SkillBuilder()
    sb.skill_id = skill_id

    @sb.global_request_interceptor()
    def log_request(handler_input):
        request = handler_input.request_envelope.request
        name = getattr(getattr(request, "intent", None), "name", None)
        log.info("%s%s", request.object_type, f" {name}" if name else "")

    def play(handler_input, track: Track, behavior=PlayBehavior.REPLACE_ALL,
             offset: int = 0, previous: Track | None = None):
        stream = Stream(
            token=track.token,
            url=library.stream_url(track.song_id),
            offset_in_milliseconds=offset,
            expected_previous_token=previous.token if previous else None,
        )
        directive = PlayDirective(play_behavior=behavior, audio_item=AudioItem(stream=stream))
        return handler_input.response_builder.add_directive(directive)

    def start(handler_input, selection):
        track = store.replace(_device_id(handler_input), selection.song_ids)
        log.info("%s (%d tracks)", selection.speech, len(selection.song_ids))
        return play(handler_input, track).speak(escape(selection.speech)).set_should_end_session(True).response

    def ask_again(handler_input, speech: str):
        return handler_input.response_builder.speak(escape(f"{speech} {WHAT_NEXT}")).ask(escape(WHAT_NEXT)).response

    def step(handler_input, offset: int, speak: bool):
        current = _context_track(handler_input)
        target = store.at(_device_id(handler_input), current, offset) if current else None
        builder = handler_input.response_builder
        if target is None:
            if speak:
                builder.speak(escape("There are no more songs in the queue." if offset > 0
                              else "There's no earlier song in the queue."))
            return builder.response
        if speak:
            song = library.song(target.song_id)
            builder.speak(escape(f"Playing {song['title']} by {song.get('artist', 'unknown artist')}"))
            builder.set_should_end_session(True)
        return play(handler_input, target).response

    # --- things the user says ------------------------------------------------------

    @sb.request_handler(can_handle_func=is_request_type("LaunchRequest"))
    def launch(handler_input):
        return handler_input.response_builder.speak(escape(f"Welcome to Subsonic! {WHAT_NEXT}")).ask(escape(
            "Try asking me to play an artist, an album, or a playlist.")).response

    @sb.request_handler(can_handle_func=is_intent_name(SEARCH_INTENT))
    def search(handler_input):
        slots = _slots(handler_input)
        log.info("search: %s", {k: v for k, v in slots.items() if v})
        try:
            return start(handler_input, routing.search_action(library, slots))
        except NotFound as e:
            return ask_again(handler_input, str(e))

    @sb.request_handler(can_handle_func=is_intent_name(PLAYLIST_INTENT))
    def playlist(handler_input):
        slots = _slots(handler_input)
        log.info("playlist: %s", {k: v for k, v in slots.items() if v})
        try:
            return start(handler_input, routing.playlist_action(library, slots))
        except NotFound as e:
            return ask_again(handler_input, str(e))

    @sb.request_handler(can_handle_func=is_intent_name("AMAZON.NextIntent"))
    def next_intent(handler_input):
        return step(handler_input, 1, speak=True)

    @sb.request_handler(can_handle_func=is_intent_name("AMAZON.PreviousIntent"))
    def previous_intent(handler_input):
        return step(handler_input, -1, speak=True)

    @sb.request_handler(can_handle_func=is_intent_name("AMAZON.StartOverIntent"))
    def start_over(handler_input):
        current = _context_track(handler_input)
        if current is None:
            return handler_input.response_builder.speak(escape("There's nothing playing.")).response
        return play(handler_input, current).set_should_end_session(True).response

    @sb.request_handler(can_handle_func=is_intent_name("AMAZON.ResumeIntent"))
    def resume(handler_input):
        current = _context_track(handler_input)
        if current is None:
            return ask_again(handler_input, "There's nothing to resume.")
        return play(handler_input, current, offset=_context_offset(handler_input)).set_should_end_session(True).response

    @sb.request_handler(can_handle_func=lambda hi: any(is_intent_name(n)(hi) for n in (
        "AMAZON.PauseIntent", "AMAZON.StopIntent", "AMAZON.CancelIntent")))
    def stop(handler_input):
        return handler_input.response_builder.add_directive(StopDirective()).set_should_end_session(True).response

    @sb.request_handler(can_handle_func=is_intent_name("AMAZON.HelpIntent"))
    def help_intent(handler_input):
        return handler_input.response_builder.speak(escape(HELP + WHAT_NEXT)).ask(escape(WHAT_NEXT)).response

    @sb.request_handler(can_handle_func=is_request_type("IntentRequest"))
    def other_intent(handler_input):
        # Shuffle, loop, repeat and anything else the model sends that we don't support.
        name = handler_input.request_envelope.request.intent.name
        log.info("unsupported intent %s", name)
        return handler_input.response_builder.speak(escape("Sorry, Subsonic can't do that.")).response

    @sb.request_handler(can_handle_func=is_request_type("SessionEndedRequest"))
    def session_ended(handler_input):
        request = handler_input.request_envelope.request
        if request.error:
            log.warning("session ended with error: %s", request.error)
        return handler_input.response_builder.response

    # --- playback events from the Echo -----------------------------------------------

    @sb.request_handler(can_handle_func=is_request_type("AudioPlayer.PlaybackStarted"))
    def playback_started(handler_input):
        track = Track.parse(handler_input.request_envelope.request.token)
        if track:
            library.scrobble(track.song_id, submission=False)  # "now playing"
        return handler_input.response_builder.response

    @sb.request_handler(can_handle_func=is_request_type("AudioPlayer.PlaybackFinished"))
    def playback_finished(handler_input):
        track = Track.parse(handler_input.request_envelope.request.token)
        if track:
            library.scrobble(track.song_id, submission=True)
        return handler_input.response_builder.response

    @sb.request_handler(can_handle_func=is_request_type("AudioPlayer.PlaybackNearlyFinished"))
    def playback_nearly_finished(handler_input):
        current = Track.parse(handler_input.request_envelope.request.token)
        upcoming = store.at(_device_id(handler_input), current, 1) if current else None
        if upcoming is None:
            return handler_input.response_builder.response
        return play(handler_input, upcoming, PlayBehavior.ENQUEUE, previous=current).response

    @sb.request_handler(can_handle_func=is_request_type("AudioPlayer.PlaybackFailed"))
    def playback_failed(handler_input):
        request = handler_input.request_envelope.request
        log.error("playback failed for %s: %s", request.token, request.error)
        return handler_input.response_builder.response

    @sb.request_handler(can_handle_func=is_request_type("PlaybackController.NextCommandIssued"))
    def next_button(handler_input):
        return step(handler_input, 1, speak=False)

    @sb.request_handler(can_handle_func=is_request_type("PlaybackController.PreviousCommandIssued"))
    def previous_button(handler_input):
        return step(handler_input, -1, speak=False)

    @sb.request_handler(can_handle_func=is_request_type("PlaybackController.PlayCommandIssued"))
    def play_button(handler_input):
        current = _context_track(handler_input)
        if current is None:
            return handler_input.response_builder.response
        return play(handler_input, current, offset=_context_offset(handler_input)).response

    @sb.request_handler(can_handle_func=is_request_type("PlaybackController.PauseCommandIssued"))
    def pause_button(handler_input):
        return handler_input.response_builder.add_directive(StopDirective()).response

    @sb.request_handler(can_handle_func=is_request_type("System.ExceptionEncountered"))
    def exception_encountered(handler_input):
        request = handler_input.request_envelope.request
        log.error("Alexa reported an error: %s", request.error)
        return handler_input.response_builder.response

    @sb.request_handler(can_handle_func=lambda hi: True)
    def anything_else(handler_input):
        # AudioPlayer.PlaybackStopped and any request type Amazon adds later.
        return handler_input.response_builder.response

    @sb.exception_handler(can_handle_func=lambda hi, e: True)
    def on_error(handler_input, exception):
        request_type = handler_input.request_envelope.request.object_type
        log.exception("error handling %s", request_type)
        if request_type.startswith(SILENT_PREFIXES):
            return handler_input.response_builder.response
        return handler_input.response_builder.speak(escape(
            "Sorry, something went wrong talking to Subsonic.")).set_should_end_session(True).response

    return sb.create()
