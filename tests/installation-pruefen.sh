#!/usr/bin/env bash
# Prueft nach setup.sh, ob alles laeuft. Als der Benutzer starten, der installiert hat.
# --ohne-dante: im Netz ist kein anderes Dante-Geraet, das den Takt vorgibt. Dann ist Stille richtig.
set -uo pipefail
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
schlecht=0
pruefe() { local was="$1"; shift; if "$@" >/dev/null 2>&1; then echo "ok      $was"; else echo "FALSCH  $was"; schlecht=1; fi; }
url="http://$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([^ ]*\).*/\1/p'):8080"

pruefe "Uhr-Dienst laeuft"                systemctl is-active inferno-uhr
pruefe "Uhr-Dienst startet mit"           systemctl is-enabled inferno-uhr
pruefe "Dante-Name mit MAC-Adresse"       grep -E 'NAME "Inferno-[0-9A-F]{12}"' /etc/alsa/conf.d/60-inferno.conf
pruefe "Mischer-Dienst laeuft"            systemctl --user is-active inferno-mischer
pruefe "Mischer-Dienst startet mit"       systemctl --user is-enabled inferno-mischer
pruefe "Dienste laufen ohne Anmeldung"    test -e "/var/lib/systemd/linger/$(id -un)"
pruefe "Weboberflaeche antwortet"         curl -fs --retry 10 --retry-delay 1 --retry-all-errors "$url/"
ton() { for _ in $(seq 45); do curl -fs "$url/api/v1/busse" | grep -q '"laeuft": true' && return; sleep 1; done; return 1; }
if [ "${1:-}" = "--ohne-dante" ]; then
    kein_takt() { for _ in $(seq 45); do systemctl --user status inferno-mischer --no-pager -n 30 | grep -q "no clock available" && return; sleep 1; done; return 1; }
    pruefe "wartet auf Takt aus dem Dante-Netz" kein_takt
else
    pruefe "Ton laeuft"                       ton
fi
if [ $schlecht = 1 ]; then
    systemctl status inferno-uhr --no-pager -n 15
    journalctl --user -u inferno-mischer -n 15 --no-pager || systemctl --user status inferno-mischer --no-pager -n 15
fi
exit $schlecht
