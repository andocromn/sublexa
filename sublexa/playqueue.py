"""A play queue per Echo, kept in SQLite so a restart doesn't lose it.

Each track handed to Alexa gets a token "<queue id>:<position>:<song id>".
AudioPlayer requests carry the token of the track they're about, so the skill
always knows where it is in the queue without guessing.
"""

import json
import os
import sqlite3
import threading
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    queue_id: str
    position: int
    song_id: str

    @property
    def token(self) -> str:
        return f"{self.queue_id}:{self.position}:{self.song_id}"

    @classmethod
    def parse(cls, token: str | None) -> "Track | None":
        if not token:
            return None
        parts = token.split(":", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            return None
        return cls(parts[0], int(parts[1]), parts[2])


class QueueStore:
    def __init__(self, state_dir: str):
        os.makedirs(state_dir, exist_ok=True)
        self._db = sqlite3.connect(os.path.join(state_dir, "queues.sqlite3"), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS queue ("
                " device_id TEXT PRIMARY KEY, queue_id TEXT NOT NULL, songs TEXT NOT NULL,"
                " updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )

    def replace(self, device_id: str, song_ids: list[str]) -> Track:
        """Start a new queue for this device and return its first track."""
        queue_id = uuid.uuid4().hex[:8]
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO queue (device_id, queue_id, songs) VALUES (?, ?, ?)",
                (device_id, queue_id, json.dumps(song_ids)),
            )
        return Track(queue_id, 0, song_ids[0])

    def _songs(self, device_id: str, queue_id: str) -> list[str] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT queue_id, songs FROM queue WHERE device_id = ?", (device_id,)
            ).fetchone()
        if not row or row[0] != queue_id:
            return None
        return json.loads(row[1])

    def at(self, device_id: str, current: Track, offset: int) -> Track | None:
        """The track `offset` places from `current` in the same queue, or None."""
        songs = self._songs(device_id, current.queue_id)
        position = current.position + offset
        if songs is None or not 0 <= position < len(songs):
            return None
        return Track(current.queue_id, position, songs[position])

    def clear(self, device_id: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM queue WHERE device_id = ?", (device_id,))
