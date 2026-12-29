# sublexa

Alexa skill ("Subsonic") that plays music from your own Airsonic-Advanced (or Subsonic)
server through an Echo.

Version 2 is a rewrite of the 2017–2020 flask-ask app that lived in `/opt/alexa`.

## Talking to it

Custom skills have to be addressed by name:

- "Alexa, ask Subsonic to play Killswitch Engage"
- "Alexa, ask Subsonic to play the album The End of Heartache"
- "Alexa, ask Subsonic to play some metalcore music" (genres are matched loosely)
- "Alexa, ask Subsonic to play random music" / "...my favorites"
- "Alexa, ask Subsonic to start the Road Trip playlist"
- "Alexa, open Subsonic" and then say what to play
- While it plays: "Alexa, next / previous / start over / pause / resume / stop"

"Alexa, play X **on** Subsonic" does not work. Alexa treats "Subsonic" as a
music service, finds none linked, and says it isn't supported on this device.
The request never reaches the skill.

## What changed from the original

- **Python 3.7 → 3.13, flask-ask → Amazon's ASK SDK.** flask-ask has been
  abandoned since 2018 and needs old Flask. The new version uses
  `ask-sdk-core` and `ask-sdk-webservice-support`, which still checks every
  request's Amazon signature, with a small Flask view in front, under gunicorn.
- **No debugger, localhost only.** The old app ran Flask's debugger on
  `0.0.0.0:4000`. The new one listens on `127.0.0.1:4000`, and only nginx can
  reach it.
- **Password out of the code.** The Airsonic login used to be in `intents.py`.
  It now lives in `/opt/sublexa/sublexa.env` (root only).
- **Requests for other skills are rejected** (`ALEXA_SKILL_ID`).
- **Airsonic API version 1.15.0.** Airsonic-Advanced rejects anything newer
  ("Incompatible Airsonic REST protocol version"). That is what broke the skill
  after the move from Subsonic 6.1.6.
- **One queue per Echo, kept on disk** (`/var/lib/sublexa/queues.sqlite3`).
  It used to be a single global queue in memory, lost on every restart.
  Every track sent to an Echo carries a token naming its queue and position, so
  "next", "previous" and the next track all follow the Echo's actual position.
- **Playback events get valid answers.** The old app answered "playback
  started", "session ended" and Alexa's error reports with 400s, which Alexa
  logged as `INVALID_RESPONSE`.
- **Searches that find nothing get a spoken answer** and the skill asks again.
  They used to crash, and the Echo got the debugger's error page.
- **Search fixes:**
  - The genre fallback never ran: it called `hasattr` on a dict.
  - "Shortest album" sorted by year.
  - "Random music" was treated as a genre.
  - Playing an artist now falls back to that artist's albums when Airsonic has
    no last.fm top songs.
- **Speech is SSML-escaped**, so a title like "Rock & Roll" can't break the
  response.
- `fuzzywuzzy` → `rapidfuzz`.

The Alexa interaction model hasn't changed. The skill still uses Amazon's
built-in `AMAZON.SearchAction<object@MusicCreativeWork>` and
`AMAZON.PlaybackAction<object@MusicPlaylist>` intents, so nothing needs
changing in the developer console.

## Layout

| File | What it does |
| --- | --- |
| `sublexa/web.py` | Flask app: `POST /alexa` (verified Alexa requests), `GET /alexa/health` |
| `sublexa/handlers.py` | What the skill says and plays for each Alexa request |
| `sublexa/routing.py` | Turns the built-in intents' slots into a search |
| `sublexa/library.py` | Airsonic searches (py-sonic) and stream URLs |
| `sublexa/playqueue.py` | Per-Echo queue in SQLite |
| `sublexa/config.py` | Settings from environment variables |
| `deploy/` | systemd unit, env file template, deploy script |
| `tests/` | End-to-end tests built from real Alexa requests (IDs scrubbed) |

## Developing

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python -m pytest
```

The tests use a fake Airsonic, so they need no server.

## Deploying

The server runs it from `/opt/sublexa/venv` as `/etc/systemd/system/sublexa.service`
(the file in `deploy/`), as user `sublexa`, on 127.0.0.1:4000. monit watches it
(`/etc/monit/conf.d/alexa-skills.conf`): it restarts it if the port stops
answering, and emails if the health check fails.

```sh
deploy/deploy.sh            # build wheel, update venv, restart (needs sudo on the server)
deploy/deploy.sh install    # update the venv only
deploy/deploy.sh check      # run the new code on 127.0.0.1:14000 and self-test
deploy/deploy.sh switch     # install the unit file and restart
```

Before the first deploy, copy `deploy/deploy.conf.example` to `deploy/deploy.conf` (not
committed) and set `HOST`, plus `PROXY` if the server reaches PyPI through a proxy.
The script expects nginx in front, forwarding `/alexa` to 127.0.0.1:4000.

Pinned versions are in `requirements.lock`. Regenerate it with
`.venv/bin/pip freeze --exclude-editable` after upgrading, leaving out the
test-only packages.

Settings (`/opt/sublexa/sublexa.env`; see `deploy/sublexa.env.example`):
`SUBSONIC_URL`, `SUBSONIC_PUBLIC_URL`, `SUBSONIC_USER`, `SUBSONIC_PASSWORD`,
`SUBSONIC_API_VERSION`, `ALEXA_SKILL_ID`, `LOG_LEVEL`, and optionally the
`http_proxy` variables, if the server needs a proxy to fetch Amazon's signing certificate.

Logs: `journalctl -u sublexa`.
