"""Decide what to play from the slots of Alexa's built-in music intents.

The interaction model uses AMAZON.SearchAction<object@MusicCreativeWork> and
AMAZON.PlaybackAction<object@MusicPlaylist>, whose slots are named like
"object.byArtist.name". Alexa fills them inconsistently ("play Metallica" may
arrive as artist, name or owner), so this follows the rules the original skill
learned by trial and error.
"""

from .library import Library, NotFound, Selection


def _strip_prefix(text: str, *prefixes: str) -> str:
    for prefix in prefixes:
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


def _remove_words(text: str, *words: str) -> str:
    kept = [w for w in text.lower().split() if w not in words]
    return " ".join(kept)


def search_action(lib: Library, slots: dict[str, str | None]) -> Selection:
    kind = (slots.get("object.type") or "").lower() or None
    name = slots.get("object.name")
    artist = slots.get("object.byArtist.name")
    owner = slots.get("object.owner.name")
    sort = slots.get("object.sort")
    genre = slots.get("object.genre")

    if name:
        name = _strip_prefix(name.lower(), "play ", "the ", "song ").replace("-", " ").strip()

    if kind == "song" and name:
        return lib.song_by_name(name, artist)
    if kind == "album":
        if name:
            return lib.album(name, artist)
        if artist or owner:
            return lib.album_by_artist(artist or owner, sort)
    if kind in ("songs", "music"):
        if artist:
            return lib.artist(artist)
        if owner and "year" in owner.lower():
            return lib.year(lib.this_year())
        if kind == "music" and name:
            return lib.genre(name)
        if name:
            return lib.artist(name)

    # No usable type: guess from the words.
    if name and artist:
        if name.startswith("album "):
            return lib.album(name[len("album "):], artist)
        return lib.song_by_name(name, artist)
    if name:
        if "random" in name:
            return lib.random_songs()
        if "favorite" in name:
            return lib.favorites()
        if "music" in name:
            return lib.genre(name)
        return lib.song_by_name(name)
    if artist:
        return lib.artist(artist)
    if owner:
        return lib.random_songs() if "random" in owner.lower() else lib.artist(owner)
    if genre:
        return lib.genre(genre)
    raise NotFound("Sorry, I didn't catch what to play.")


def playlist_action(lib: Library, slots: dict[str, str | None]) -> Selection:
    name = slots.get("object.name")
    owner = slots.get("object.owner.name")
    words = " ".join(part for part in (owner, name) if part)
    cleaned = _remove_words(words, "play", "start", "playlist", "the")
    if not cleaned:
        raise NotFound("Sorry, I didn't catch which playlist.")
    if not slots.get("object.type"):
        if "favorite" in cleaned:
            return lib.favorites()
        if "year" in cleaned:
            year = lib.this_year()
            return lib.year(year - 1 if "last" in cleaned else year)
    return lib.playlist(cleaned)
