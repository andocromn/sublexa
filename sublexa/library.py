"""Finding music in Airsonic and turning it into a list of songs to play."""

import datetime
import hashlib
import logging
import random
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import libsonic
from rapidfuzz import fuzz, process

from .config import Config

log = logging.getLogger(__name__)

MAX_TRACKS = 15
FUZZY_CUTOFF = 60


class NotFound(Exception):
    """Nothing matched. The message is spoken to the user."""


@dataclass
class Selection:
    speech: str
    song_ids: list[str]


def _as_list(items) -> list[dict]:
    """Subsonic returns a dict instead of a one-item list when there's a single result."""
    if not items:
        return []
    return [items] if isinstance(items, dict) else list(items)


def _shuffled(songs: list[dict], limit: int = MAX_TRACKS) -> list[dict]:
    songs = list(songs)
    random.shuffle(songs)
    return songs[:limit]


def _best(query: str, choices: dict[str, str]) -> str | None:
    """Return the key of the choice whose name best matches query, or None."""
    if not choices:
        return None
    match = process.extractOne(query, choices, scorer=fuzz.WRatio, score_cutoff=FUZZY_CUTOFF)
    return match[2] if match else None


def _first_up(songs: list[dict]) -> str:
    return f"first up is {songs[0]['title']} by {songs[0].get('artist', 'unknown artist')}"


class Library:
    def __init__(self, config: Config, connection=None):
        self._config = config
        if connection is None:
            parts = urlsplit(config.subsonic_url)
            connection = libsonic.Connection(
                f"{parts.scheme}://{parts.hostname}",
                config.user,
                config.password,
                port=parts.port or (443 if parts.scheme == "https" else 80),
                appName="Alexa",
                apiVersion=config.api_version,
            )
        self._conn = connection

    # --- streaming and scrobbling -------------------------------------------------

    def stream_url(self, song_id: str) -> str:
        salt = secrets.token_hex(6)
        token = hashlib.md5((self._config.password + salt).encode()).hexdigest()
        query = urlencode({
            "id": song_id, "u": self._config.user, "t": token, "s": salt,
            "c": "Alexa", "v": self._config.api_version,
        })
        return f"{self._config.public_url}/rest/stream?{query}"

    def song(self, song_id: str) -> dict:
        return self._conn.getSong(song_id)["song"]

    def scrobble(self, song_id: str, submission: bool) -> None:
        try:
            self._conn.scrobble(song_id, submission=submission)
        except Exception:
            log.warning("scrobble of %s failed", song_id, exc_info=True)

    def ping(self) -> bool:
        return self._conn.ping()

    # --- searches -----------------------------------------------------------------

    def _search(self, query: str, artists=0, albums=0, songs=0) -> dict:
        result = self._conn.search3(query, artistCount=artists, albumCount=albums, songCount=songs)
        return result.get("searchResult3") or {}

    def _find_artist(self, name: str) -> dict:
        artists = _as_list(self._search(name, artists=5).get("artist"))
        if not artists:
            raise NotFound(f"I couldn't find an artist called {name}.")
        best = _best(name, {a["id"]: a["name"] for a in artists})
        return next(a for a in artists if a["id"] == best) if best else artists[0]

    def _album_songs(self, album_id: str) -> tuple[dict, list[dict]]:
        album = self._conn.getAlbum(album_id)["album"]
        return album, _as_list(album.get("song"))

    def song_by_name(self, name: str, artist: str | None = None) -> Selection:
        query = f"{name} {artist}" if artist else name
        found = _as_list(self._search(query, songs=10).get("song"))
        if not found and artist:
            found = _as_list(self._search(name, songs=10).get("song"))
        if not found:
            raise NotFound(f"I couldn't find a song called {name}.")
        if artist:
            best = _best(artist, {s["id"]: s.get("artist", "") for s in found})
            found.sort(key=lambda s: s["id"] != best)
        song = found[0]
        return Selection(f"Playing {song['title']} by {song.get('artist', 'unknown artist')}", [song["id"]])

    def album(self, name: str, artist: str | None = None) -> Selection:
        query = f"{artist} {name}" if artist else name
        albums = _as_list(self._search(query, albums=5).get("album"))
        if not albums and artist:
            albums = _as_list(self._search(name, albums=5).get("album"))
        if not albums:
            raise NotFound(f"I couldn't find an album called {name}.")
        best = _best(name, {a["id"]: a["name"] for a in albums}) or albums[0]["id"]
        album, songs = self._album_songs(best)
        if not songs:
            raise NotFound(f"The album {album['name']} has no songs.")
        return Selection(f"Playing the album {album['name']} by {album.get('artist', 'unknown artist')}",
                         [s["id"] for s in songs])

    def album_by_artist(self, artist: str, sort: str | None = None) -> Selection:
        found = self._find_artist(artist)
        albums = _as_list(self._conn.getArtist(found["id"])["artist"].get("album"))
        if not albums:
            raise NotFound(f"I couldn't find any albums by {found['name']}.")
        random.shuffle(albums)
        sort = (sort or "").lower()
        if any(word in sort for word in ("new", "late", "recent")):
            albums.sort(key=lambda a: a.get("year", 0), reverse=True)
        elif "old" in sort or "first" in sort:
            albums.sort(key=lambda a: a.get("year", 9999))
        elif "long" in sort:
            albums.sort(key=lambda a: a.get("duration", 0), reverse=True)
        elif "short" in sort:
            albums.sort(key=lambda a: a.get("duration", 0))
        album, songs = self._album_songs(albums[0]["id"])
        return Selection(f"Playing the album {album['name']} by {album.get('artist', found['name'])}",
                         [s["id"] for s in songs])

    def artist(self, name: str) -> Selection:
        found = self._find_artist(name)
        songs = _as_list((self._conn.getTopSongs(found["name"], 20).get("topSongs") or {}).get("song"))
        if not songs:
            # Top songs come from last.fm and are often empty; fall back to the artist's own albums.
            for album in _as_list(self._conn.getArtist(found["id"])["artist"].get("album")):
                songs.extend(self._album_songs(album["id"])[1])
        if not songs:
            raise NotFound(f"I couldn't find any songs by {found['name']}.")
        songs = _shuffled(songs)
        return Selection(f"Playing songs by {found['name']}, {_first_up(songs)}", [s["id"] for s in songs])

    def genre(self, name: str) -> Selection:
        cleaned = name.lower().replace("music", "").replace("play", "").strip()
        genres = _as_list((self._conn.getGenres().get("genres") or {}).get("genre"))
        best = _best(cleaned, {g["value"]: g["value"] for g in genres})
        if not best:
            raise NotFound(f"I couldn't find a genre called {cleaned}.")
        songs = _as_list((self._conn.getRandomSongs(MAX_TRACKS, genre=best).get("randomSongs") or {}).get("song"))
        if not songs:
            songs = _as_list((self._conn.getSongsByGenre(best, 100).get("songsByGenre") or {}).get("song"))
        if not songs:
            raise NotFound(f"There are no songs in the genre {best}.")
        songs = _shuffled(songs)
        return Selection(f"Playing {best}, {_first_up(songs)}", [s["id"] for s in songs])

    def playlist(self, name: str) -> Selection:
        playlists = _as_list((self._conn.getPlaylists().get("playlists") or {}).get("playlist"))
        exact = [p for p in playlists if p["name"].lower() == name.lower()]
        best = exact[0]["id"] if exact else _best(name, {p["id"]: p["name"] for p in playlists})
        if not best:
            raise NotFound(f"I couldn't find a playlist called {name}.")
        playlist = self._conn.getPlaylist(best)["playlist"]
        songs = _as_list(playlist.get("entry"))
        if not songs:
            raise NotFound(f"The playlist {playlist['name']} is empty.")
        return Selection(f"Playing the {playlist['name']} playlist", [s["id"] for s in songs])

    def favorites(self) -> Selection:
        songs = _as_list((self._conn.getStarred2().get("starred2") or {}).get("song"))
        if not songs:
            raise NotFound("You don't have any favorite songs yet.")
        songs = _shuffled(songs)
        return Selection(f"Playing favorite songs, {_first_up(songs)}", [s["id"] for s in songs])

    def random_songs(self) -> Selection:
        songs = _as_list((self._conn.getRandomSongs(MAX_TRACKS).get("randomSongs") or {}).get("song"))
        if not songs:
            raise NotFound("I couldn't find any songs.")
        return Selection(f"Playing random songs, {_first_up(songs)}", [s["id"] for s in songs])

    def year(self, year: int) -> Selection:
        songs = _as_list((self._conn.getRandomSongs(MAX_TRACKS, fromYear=year, toYear=year)
                        .get("randomSongs") or {}).get("song"))
        if not songs:
            raise NotFound(f"I couldn't find any songs from {year}.")
        return Selection(f"Playing songs from {year}, {_first_up(songs)}", [s["id"] for s in songs])

    @staticmethod
    def this_year() -> int:
        return datetime.date.today().year
