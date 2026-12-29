#!/usr/bin/env bash
# Richtet auf Debian 13 alles ein: Inferno (Dante), Uhr-Dienst und Mischer mit Autostart.
#
#   bash setup.sh                            Anschluss automatisch, Dante-Name Inferno-<MAC-Adresse>
#   bash setup.sh enp1s0                     Anschluss selbst angeben
#   GERAETENAME=Studio-1 bash setup.sh       eigener Dante-Name
#
# Als normaler Benutzer starten, nicht mit sudo davor.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in -*) sed -n '2,8s/^# \{0,1\}//p' "$0"; exit 1 ;; esac
grep -qw avx2 /proc/cpuinfo || { echo "FEHLER: Dieser Prozessor hat kein AVX2." >&2; exit 1; }

bash inferno-installieren.sh "$@"
printf '\n==> Mischer bauen und einrichten\n'
bash mischer/bauen.sh
bash mischer/mischer.sh einrichten
sleep 8
bash mischer/mischer.sh log | tail -n 5
printf '\nFERTIG. Im Browser oeffnen: http://%s:8080\n' "$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([^ ]*\).*/\1/p')"
