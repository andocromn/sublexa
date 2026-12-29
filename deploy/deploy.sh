#!/bin/sh
# Deploy sublexa to the server named in deploy/deploy.conf (see deploy.conf.example).
# Run from this repo on your own machine.
#
#   deploy/deploy.sh install   copy code, build/refresh /opt/sublexa/venv (service untouched)
#   deploy/deploy.sh check     run the new code on 127.0.0.1:14000 for a quick self-test
#   deploy/deploy.sh switch    install the systemd unit and restart sublexa
#   deploy/deploy.sh           install + switch (for later updates)
#
# Needs passwordless sudo on the server, or run the printed steps by hand.
set -eu

cd "$(dirname "$0")/.."
[ -f deploy/deploy.conf ] && . deploy/deploy.conf
: "${HOST:?set HOST (user@server) in deploy/deploy.conf}"
PROXY=${PROXY:-}   # proxy for pip on the server, if it needs one

install() {
    rm -rf dist build
    .venv/bin/pip wheel -q --no-deps -w dist .
    tar -c requirements.lock dist deploy/sublexa.service deploy/sublexa.env.example deploy/wheels |
        ssh "$HOST" 'rm -rf ~/sublexa-src && mkdir ~/sublexa-src && tar -x -C ~/sublexa-src'
    rm -rf build
    ssh "$HOST" "PROXY=$PROXY sh -s" <<'EOF'
set -eu
dpkg -s python3-venv >/dev/null 2>&1 || sudo apt-get install -y python3-venv
sudo install -d -o root -g root -m 755 /opt/sublexa
[ -x /opt/sublexa/venv/bin/python ] || sudo python3 -m venv /opt/sublexa/venv
sudo env http_proxy=$PROXY https_proxy=$PROXY /opt/sublexa/venv/bin/pip install -q --upgrade pip
sudo env http_proxy=$PROXY https_proxy=$PROXY /opt/sublexa/venv/bin/pip install -q \
    -r ~/sublexa-src/requirements.lock
# oscrypto 1.3.0 (latest on PyPI) cannot parse OpenSSL 3.5.10+; deploy/wheels holds a
# build of upstream commit d5f3437, which fixes it. See deploy/wheels/README.
sudo /opt/sublexa/venv/bin/pip install -q --no-deps --force-reinstall ~/sublexa-src/deploy/wheels/*.whl
sudo /opt/sublexa/venv/bin/pip install -q --no-deps --force-reinstall ~/sublexa-src/dist/sublexa-*.whl
if ! sudo test -f /opt/sublexa/sublexa.env; then
    sudo install -o root -g root -m 600 ~/sublexa-src/deploy/sublexa.env.example /opt/sublexa/sublexa.env
    echo "Created /opt/sublexa/sublexa.env from the example: set SUBSONIC_PASSWORD before switching." >&2
fi
# Import the app with the server's own libraries, so a broken dependency stops
# the deploy here instead of crash-looping the service after a restart.
(cd /tmp && /opt/sublexa/venv/bin/python -c "import sublexa.web") || { echo "import check failed: not switching" >&2; exit 1; }
echo "installed: $(/opt/sublexa/venv/bin/python --version), sublexa $(/opt/sublexa/venv/bin/pip show sublexa | sed -n 's/^Version: //p')"
EOF
}

check() {
    ssh "$HOST" sh -s <<'EOF'
set -eu
sudo sh -c 'set -a; . /opt/sublexa/sublexa.env; set +a; export SUBLEXA_STATE_DIR=$(mktemp -d); chown sublexa $SUBLEXA_STATE_DIR
    exec setpriv --reuid=sublexa --regid=sublexa --init-groups \
    timeout 15 /opt/sublexa/venv/bin/gunicorn --bind 127.0.0.1:14000 --workers 1 --no-control-socket "sublexa.web:create_app()"' &
sleep 4
python3 - <<'PY'
import json, urllib.request, urllib.error
health = urllib.request.urlopen("http://127.0.0.1:14000/alexa/health", timeout=5)
print("health:", health.status, json.load(health))
try:
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:14000/alexa", data=b"{}",
                           headers={"Content-Type": "application/json"}), timeout=5)
    print("unsigned request: ACCEPTED (bad)")
except urllib.error.HTTPError as e:
    print("unsigned request rejected:", e.code)
PY
wait || true
EOF
}

switch() {
    ssh "$HOST" sh -s <<'EOF'
set -eu
sudo install -o root -g root -m 644 ~/sublexa-src/deploy/sublexa.service /etc/systemd/system/sublexa.service
sudo rm -rf /etc/systemd/system/sublexa.service.d
sudo systemctl daemon-reload
sudo systemctl enable sublexa
sudo systemctl restart sublexa
sleep 3
systemctl is-active sublexa
ss -ltn | grep ':4000 '
python3 -c 'import urllib.request as u; print("health:", u.urlopen("http://127.0.0.1:4000/alexa/health").read().decode())'
EOF
}


case "${1:-all}" in
    install) install ;;
    check) check ;;
    switch) switch ;;
    all) install; switch ;;
    *) echo "usage: $0 [install|check|switch]" >&2; exit 2 ;;
esac
