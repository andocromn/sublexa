"""End-to-end tests: real Alexa request JSON in, skill response JSON out."""

from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import unescape

from sublexa.playqueue import Track


def post(client, body):
    resp = client.post("/alexa", json=body)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["response"]


def intent(fixture, name, **slots):
    body = fixture("search_artist")
    body["request"]["intent"]["name"] = name
    for slot in body["request"]["intent"]["slots"].values():
        slot.pop("value", None)
    for key, value in slots.items():
        slot_name = key.replace("__", ".").replace("_", ".")
        body["request"]["intent"]["slots"][slot_name] = {"name": slot_name, "value": value}
    return body


def search(fixture, **slots):
    return intent(fixture, "AMAZON.SearchAction<object@MusicCreativeWork>", **slots)


def audio_event(fixture, kind, token=None, context_token=None, offset=0):
    body = fixture("playback_started")
    body["request"]["type"] = kind
    body["request"]["token"] = token
    body["context"]["AudioPlayer"] = {"token": context_token or token,
                                      "offsetInMilliseconds": offset, "playerActivity": "PLAYING"}
    return body


def with_player(body, token, offset=0):
    body["context"]["AudioPlayer"] = {"token": token, "offsetInMilliseconds": offset,
                                      "playerActivity": "STOPPED"}
    return body


def play_directive(response):
    directives = response.get("directives") or []
    assert len(directives) == 1, response
    return directives[0]


def speech(response):
    ssml = response["outputSpeech"]["ssml"]
    assert ssml.startswith("<speak>") and ssml.endswith("</speak>")
    return unescape(ssml[len("<speak>"):-len("</speak>")])


def test_launch(client, fixture):
    response = post(client, fixture("launch"))
    assert speech(response).startswith("Welcome to Subsonic!")
    assert response["shouldEndSession"] is False


def test_real_artist_request_falls_back_to_albums_without_top_songs(client, fixture):
    response = post(client, fixture("search_artist"))  # "play Killswitch engage"
    assert speech(response).startswith("Playing songs by Killswitch Engage, first up is")
    directive = play_directive(response)
    assert directive["playBehavior"] == "REPLACE_ALL"
    stream = directive["audioItem"]["stream"]
    track = Track.parse(stream["token"])
    assert track.position == 0
    query = parse_qs(urlsplit(stream["url"]).query)
    assert stream["url"].startswith("https://subsonic.example/rest/stream?")
    assert query["v"] == ["1.15.0"] and query["id"] == [track.song_id] and "p" not in query


def test_album_by_name(client, fixture):
    response = post(client, search(fixture, object__type="album", object__name="the end of heartache"))
    assert speech(response) == "Playing the album The End of Heartache by Killswitch Engage"


def test_newest_album_by_artist(client, fixture):
    response = post(client, search(fixture, object__type="album",
                                   object__byArtist__name="killswitch", object__sort="newest"))
    assert speech(response) == "Playing the album As Daylight Dies by Killswitch Engage"


def test_song_by_name(client, fixture):
    response = post(client, search(fixture, object__type="song", object__name="play my curse"))
    assert speech(response) == "Playing My Curse by Killswitch Engage"


def test_genre_with_fuzzy_match(client, fixture):
    response = post(client, search(fixture, object__type="music", object__name="metal core"))
    assert speech(response).startswith("Playing Metalcore, first up is")


def test_not_found_keeps_session_open(client, fixture):
    response = post(client, search(fixture, object__byArtist__name="nobody we know"))
    assert speech(response).startswith("I couldn't find an artist called nobody we know.")
    assert response["shouldEndSession"] is False
    assert "directives" not in response


def test_empty_genre_is_not_a_crash(client, fixture):
    response = post(client, search(fixture, object__genre="jazz"))
    assert speech(response).startswith("There are no songs in the genre Jazz.")


def test_playlist_and_favorites(client, fixture):
    name = "AMAZON.PlaybackAction<object@MusicPlaylist>"
    response = post(client, intent(fixture, name, object__name="the road trip playlist"))
    assert speech(response) == "Playing the Road Trip playlist"
    response = post(client, intent(fixture, name, object__name="my favorites"))
    assert speech(response).startswith("Playing favorite songs")


def test_queue_walk_through_audio_events(client, fixture, conn):
    first = play_directive(post(client, search(fixture, object__type="album",
                                               object__name="the end of heartache")))
    token1 = first["audioItem"]["stream"]["token"]

    assert post(client, audio_event(fixture, "AudioPlayer.PlaybackStarted", token1)) == {}
    assert conn.scrobbled == [("s1", False)]

    nearly = post(client, audio_event(fixture, "AudioPlayer.PlaybackNearlyFinished", token1))
    enqueue = play_directive(nearly)
    assert enqueue["playBehavior"] == "ENQUEUE"
    assert enqueue["audioItem"]["stream"]["expectedPreviousToken"] == token1
    token2 = enqueue["audioItem"]["stream"]["token"]
    assert Track.parse(token2).song_id == "s2"
    assert "outputSpeech" not in nearly and "shouldEndSession" not in nearly

    post(client, audio_event(fixture, "AudioPlayer.PlaybackFinished", token1))
    assert conn.scrobbled[-1] == ("s1", True)

    # Last song of the album: nothing more to enqueue.
    assert post(client, audio_event(fixture, "AudioPlayer.PlaybackNearlyFinished", token2)) == {}


def test_next_previous_and_resume_by_voice(client, fixture):
    first = play_directive(post(client, search(fixture, object__type="album",
                                               object__name="the end of heartache")))
    token1 = first["audioItem"]["stream"]["token"]

    response = post(client, with_player(intent(fixture, "AMAZON.NextIntent"), token1))
    assert speech(response) == "Playing Rose of Sharyn by Killswitch Engage"
    token2 = play_directive(response)["audioItem"]["stream"]["token"]

    response = post(client, with_player(intent(fixture, "AMAZON.NextIntent"), token2))
    assert speech(response) == "There are no more songs in the queue."

    response = post(client, with_player(intent(fixture, "AMAZON.PreviousIntent"), token2))
    assert play_directive(response)["audioItem"]["stream"]["token"] == token1

    response = post(client, with_player(intent(fixture, "AMAZON.PauseIntent"), token2))
    assert play_directive(response)["type"] == "AudioPlayer.Stop"

    response = post(client, with_player(intent(fixture, "AMAZON.ResumeIntent"), token2, offset=4200))
    stream = play_directive(response)["audioItem"]["stream"]
    assert stream["token"] == token2 and stream["offsetInMilliseconds"] == 4200


def test_queue_survives_restart(config, library, fixture):
    from sublexa.playqueue import QueueStore
    from sublexa.web import create_app

    client1 = create_app(config, library, QueueStore(config.state_dir)).test_client()
    first = play_directive(post(client1, search(fixture, object__type="album",
                                                object__name="the end of heartache")))
    token1 = first["audioItem"]["stream"]["token"]

    client2 = create_app(config, library, QueueStore(config.state_dir)).test_client()
    nearly = post(client2, audio_event(fixture, "AudioPlayer.PlaybackNearlyFinished", token1))
    assert Track.parse(play_directive(nearly)["audioItem"]["stream"]["token"]).song_id == "s2"


def test_old_tokens_from_previous_skill_are_ignored(client, fixture):
    # The Echo may still hold a token from the old flask-ask version (a bare UUID).
    body = fixture("playback_started")
    body["request"]["type"] = "AudioPlayer.PlaybackNearlyFinished"
    assert post(client, body) == {}
    response = post(client, with_player(intent(fixture, "AMAZON.NextIntent"),
                                        body["request"]["token"]))
    assert speech(response) == "There are no more songs in the queue."


def test_events_that_used_to_fail(client, fixture):
    # These all got 400 / INVALID_RESPONSE from the flask-ask version.
    assert post(client, fixture("playback_started")) == {}
    assert post(client, fixture("exception_encountered")) == {}
    assert post(client, fixture("session_ended_error")) == {}


def test_unsupported_intent(client, fixture):
    response = post(client, intent(fixture, "AMAZON.ShuffleOnIntent"))
    assert speech(response) == "Sorry, Subsonic can't do that."


def test_wrong_skill_id_is_rejected(client, fixture):
    body = fixture("launch")
    body["context"]["System"]["application"]["applicationId"] = "amzn1.ask.skill.someone-else"
    body["session"]["application"]["applicationId"] = "amzn1.ask.skill.someone-else"
    response = client.post("/alexa", json=body)
    assert response.status_code == 400


def test_unsigned_request_rejected_when_verifying(config, library, store, fixture):
    from dataclasses import replace
    from sublexa.web import create_app

    client = create_app(replace(config, verify_requests=True), library, store).test_client()
    response = client.post("/alexa", json=fixture("launch"))
    assert response.status_code == 400


def test_health(client):
    response = client.get("/alexa/health")
    assert response.status_code == 200 and response.get_json() == {"airsonic": True}


def test_titles_with_ssml_characters_are_escaped(client, fixture, conn):
    conn.SONGS = [dict(conn.SONGS[0], id="s9", title="Rock & Roll <Live>")]
    response = post(client, search(fixture, object__type="song", object__name="rock & roll <live>"))
    assert "&amp;" in response["outputSpeech"]["ssml"] and "&lt;Live&gt;" in response["outputSpeech"]["ssml"]
    assert speech(response) == "Playing Rock & Roll <Live> by Killswitch Engage"


def test_random_music_is_not_a_genre(client, fixture):
    response = post(client, search(fixture, object__name="random music"))
    assert speech(response).startswith("Playing random songs")
