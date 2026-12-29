#!/usr/bin/env bash
# Richtet auf Debian 13 alles ein: Inferno (Dante), Uhr-Dienst und Mischer mit Autostart.
# Nochmal starten bringt alles auf den neuesten Stand.
#
#   bash setup.sh                            Anschluss automatisch, Dante-Name Inferno-<MAC-Adresse>
#   bash setup.sh enp1s0                     Anschluss selbst angeben
#   GERAETENAME=Studio-1 bash setup.sh       eigener Dante-Name
#
# Als normaler Benutzer starten, nicht mit sudo davor. Geht auch direkt von GitHub, siehe README.
set -euo pipefail

PROJEKT=https://github.com/DerHoffmann/DigiHub-Dante-Linux-Matrix.git
ORDNER="$HOME/DigiHub-Dante-Linux-Matrix"

fehler() { printf '\nFEHLER: %s\n' "$*" >&2; exit 1; }

# Alles in einer Funktion, damit bei "wget | bash" erst nach dem vollstaendigen Laden etwas passiert.
main() {
    case "${1:-}" in -*) echo "Aufruf: bash setup.sh [Netzwerkanschluss]"; exit 1 ;; esac
    [ "$(id -u)" -ne 0 ] || fehler "Bitte als normaler Benutzer starten, ohne sudo davor."
    command -v sudo >/dev/null || fehler "sudo fehlt. Als root ausfuehren: apt install sudo && usermod -aG sudo $USER   Danach neu anmelden."
    grep -q '^VERSION_ID="13"' /etc/os-release && grep -q '^ID=debian' /etc/os-release || fehler "Dieses Skript ist fuer Debian 13 gedacht."
    grep -qw avx2 /proc/cpuinfo || fehler "Dieser Prozessor hat kein AVX2 (noetig: Intel ab etwa 2013, AMD ab etwa 2015)."

    local hier
    hier="$(cd "$(dirname "${BASH_SOURCE[0]:-/}")" && pwd)"
    if [ ! -f "$hier/inferno-installieren.sh" ]; then      # direkt von GitHub gestartet
        printf '\n==> Projekt nach %s holen\n' "$ORDNER"
        command -v git >/dev/null || { sudo apt-get update; sudo apt-get install -y git ca-certificates; }
        if [ -d "$ORDNER/.git" ]; then git -C "$ORDNER" pull --ff-only; else git clone "$PROJEKT" "$ORDNER"; fi
        exec bash "$ORDNER/setup.sh" "$@" </dev/null
    fi
    cd "$hier"

    bash inferno-installieren.sh "$@"
    printf '\n==> Mischer bauen und einrichten\n'
    bash mischer/bauen.sh
    bash mischer/mischer.sh einrichten

    local url
    url="http://$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([^ ]*\).*/\1/p'):8080"
    for _ in $(seq 30); do
        if curl -fs -o /dev/null -m 2 "$url/"; then
            printf '\nFERTIG. Im Browser oeffnen: %s\n' "$url"
            return
        fi
        sleep 1
    done
    bash mischer/mischer.sh log | tail -n 15
    fehler "Die Weboberflaeche antwortet nicht. Bitte die Zeilen oben schicken."
}

main "$@"
