#!/usr/bin/env bash
# Mischer bedienen:  bash mischer.sh start | stop | neustart | status | log | einrichten | name [NAME]
# "einrichten" legt den Dienst an, damit der Mischer mit dem Rechner startet.
# "name" aendert den Namen im Dante-Netz, ohne Angabe in Inferno-<MAC-Adresse>.
set -euo pipefail
cd "$(dirname "$0")"
DIENST=inferno-mischer.service
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

anschluss() { ip -4 route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1; }
netz() { # eigene IPv4-Adresse mit Netz, z. B. 192.168.1.50/24
    local dev
    dev="$(anschluss)"
    [ -z "$dev" ] || ip -4 -o addr show dev "$dev" scope global | awk '{print $4; exit}'
}
umbenennen() { # Name im Dante-Netz aendern; Geraete, die uns empfangen, wechseln mit
    local konf=/etc/alsa/conf.d/60-inferno.conf alt neu="${1:-}" mac url antwort
    if [ -z "$neu" ]; then
        mac="$(tr -d ':' < "/sys/class/net/$(anschluss)/address")"
        neu="Inferno-${mac^^}"
    fi
    [[ "$neu" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,29}[A-Za-z0-9])?$ ]] || { echo "Nur Buchstaben, Ziffern und Bindestriche, hoechstens 31 Zeichen." >&2; exit 1; }
    alt="$(sed -n 's/^ *NAME "\(.*\)"$/\1/p' "$konf")"
    [ "$alt" != "$neu" ] || { echo "Heisst schon $neu."; return; }
    echo "$alt wird zu $neu. Der Ton ist kurz weg."
    sudo sed -i "s/^\( *NAME \)\".*\"$/\1\"$neu\"/" "$konf"
    systemctl --user restart $DIENST
    url="http://$(netz | cut -d/ -f1):8080/api/set"
    for _ in 1 2 3 4 5 6; do   # Geraete tauchen erst nach und nach auf
        sleep 5
        antwort="$(curl -s -m 20 -H 'X-Mischer: 1' -d "{\"t\":\"umbenannt\",\"alt\":\"$alt\"}" "$url" || echo "Mischer antwortet nicht")"
    done
    case "$antwort" in *'"ok"'*) echo "Fertig, die Verbindungen sind uebernommen." ;; *) echo "Bitte Verbindungen pruefen: $antwort" >&2; exit 1 ;; esac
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
    name) umbenennen "${2:-}" ;;
    start) systemctl --user start $DIENST; echo "Gestartet: http://$(netz | cut -d/ -f1):8080" ;;
    stop) systemctl --user stop $DIENST; echo "Gestoppt, startet mit dem Rechner wieder." ;;
    neustart) systemctl --user restart $DIENST; echo "Neu gestartet." ;;
    status) systemctl --user --no-pager status $DIENST ;;
    log) journalctl --user -u $DIENST -n 40 --no-pager 2>/dev/null || systemctl --user --no-pager -n 40 status $DIENST ;;
    *) sed -n '2,4s/^# //p' "$0"; exit 1 ;;
esac
