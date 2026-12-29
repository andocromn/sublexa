import copy
import json
from pathlib import Path

import pytest

from sublexa.config import Config
from sublexa.library import Library
from sublexa.playqueue import QueueStore
from sublexa.web import create_app

FIXTURES = Path(__file__).parent / "fixtures"


def song(sid, title, artist="Killswitch Engage", year=2004):
    return {"id": sid, "title": title, "artist": artist, "year": year}


class FakeConnection:
    """Stands in for libsonic.Connection with a tiny library."""

    SONGS = [song("s1", "The End of Heartache"), song("s2", "Rose of Sharyn"),
             song("s3", "My Curse", year=2006)]

    def __init__(self):
        self.scrobbled = []

    def ping(self):
        return True

    def search3(self, query, artistCount=0, albumCount=0, songCount=0, **_):
        q = query.lower()
        result = {}
        if artistCount and "killswitch" in q:
            result["artist"] = [{"id": "ar1", "name": "Killswitch Engage"}]
        if albumCount and "heartache" in q:
            result["album"] = [{"id": "al1", "name": "The End of Heartache"}]
        if songCount:
            hits = [s for s in self.SONGS if s["title"].lower() in q or q in s["title"].lower()]
            if hits:
                result["song"] = hits
        return {"searchResult3": result}

    def getTopSongs(self, artist, count=50):
        return {"topSongs": {}}  # Airsonic without last.fm: empty

    def getArtist(self, aid):
        return {"artist": {"id": aid, "name": "Killswitch Engage", "album": [
            {"id": "al1", "name": "The End of Heartache", "year": 2004, "duration": 100},
            {"id": "al2", "name": "As Daylight Dies", "year": 2006, "duration": 200}]}}

    def getAlbum(self, aid):
        if aid == "al1":
            return {"album": {"id": "al1", "name": "The End of Heartache", "artist": "Killswitch Engage",
                              "song": self.SONGS[:2]}}
        return {"album": {"id": "al2", "name": "As Daylight Dies", "artist": "Killswitch Engage",
                          "song": self.SONGS[2]}}  # single song comes back as a dict, not a list

    def getSong(self, sid):
        return {"song": next(s for s in self.SONGS if s["id"] == sid)}

    def getGenres(self):
        return {"genres": {"genre": [{"value": "Metalcore"}, {"value": "Jazz"}]}}

    def getRandomSongs(self, size=10, genre=None, fromYear=None, toYear=None, **_):
        songs = [s for s in self.SONGS if not fromYear or s["year"] == fromYear]
        if genre == "Jazz":
            songs = []
        return {"randomSongs": {"song": songs} if songs else {}}

    def getSongsByGenre(self, genre, count=10, offset=0, **_):
        return {"songsByGenre": {}}

    def getPlaylists(self):
        return {"playlists": {"playlist": [{"id": "p1", "name": "Road Trip"}]}}

    def getPlaylist(self, pid):
        return {"playlist": {"id": pid, "name": "Road Trip", "entry": self.SONGS}}

    def getStarred2(self):
        return {"starred2": {"song": [self.SONGS[1]]}}

    def scrobble(self, sid, submission=True, listenTime=None):
        self.scrobbled.append((sid, submission))
        return True


@pytest.fixture
def config(tmp_path):
    return Config(
        subsonic_url="http://127.0.0.1:4040", public_url="https://subsonic.example",
        user="listener", password="secret", api_version="1.15.0",
        skill_id="amzn1.ask.skill.00000000-0000-0000-0000-000000000000",
        state_dir=str(tmp_path), verify_requests=False, log_level="DEBUG",
    )


@pytest.fixture
def conn():
    return FakeConnection()


@pytest.fixture
def library(config, conn):
    return Library(config, connection=conn)


@pytest.fixture
def store(config):
    return QueueStore(config.state_dir)


@pytest.fixture
def client(config, library, store):
    return create_app(config, library, store).test_client()


@pytest.fixture
def fixture():
    def load(name):
        return copy.deepcopy(json.loads((FIXTURES / f"{name}.json").read_text()))
    return load
