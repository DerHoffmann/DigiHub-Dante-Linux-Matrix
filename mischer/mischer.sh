#!/usr/bin/env bash
# Mischer in der VM bedienen:  bash mischer.sh start | stop | neustart | status | log | einrichten
# "einrichten" legt den Dienst an, damit der Mischer mit der VM startet.
set -euo pipefail
cd "$(dirname "$0")"
DIENST=inferno-mischer.service
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

netz() { # eigene IPv4-Adresse mit Netz, z. B. 192.168.1.50/24
    local dev
    dev="$(ip -4 route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1)"
    [ -z "$dev" ] || ip -4 -o addr show dev "$dev" scope global | awk '{print $4; exit}'
}
bauen() {
    local f
    for f in mischer.c aec.cpp aec.h eq.h rta.h bauen.sh; do
        if [ ! -x mischer ] || [ "$f" -nt mischer ]; then bash bauen.sh; return; fi
    done
}

case "${1:-}" in
    dienst) # wird vom Dienst aufgerufen; wartet nach dem Booten auf das Netz
        bauen
        until adresse="$(netz)" && [ -n "$adresse" ]; do sleep 2; done
        exec python3 -u server.py --adresse "$adresse" ;;
    einrichten)
        mkdir -p ~/.config/systemd/user
        cat > ~/.config/systemd/user/$DIENST <<UNIT
[Unit]
Description=Inferno Mischer mit Weboberflaeche
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/env bash "$PWD/mischer.sh" dienst
Restart=always
RestartSec=3
TimeoutStopSec=15

[Install]
WantedBy=default.target
UNIT
        loginctl enable-linger 2>/dev/null || sudo loginctl enable-linger "$(id -un)"
        systemctl --user daemon-reload
        systemctl --user enable $DIENST
        systemctl --user restart $DIENST ;;
    start) systemctl --user start $DIENST; echo "Gestartet: http://$(netz | cut -d/ -f1):8080" ;;
    stop) systemctl --user stop $DIENST; echo "Gestoppt, startet mit der VM wieder." ;;
    neustart) systemctl --user restart $DIENST; echo "Neu gestartet." ;;
    status) systemctl --user --no-pager status $DIENST ;;
    log) journalctl --user -u $DIENST -n 40 --no-pager 2>/dev/null || systemctl --user --no-pager -n 40 status $DIENST ;;
    *) sed -n '2,3s/^# //p' "$0"; exit 1 ;;
esac
