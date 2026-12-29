#!/usr/bin/env bash
# Installiert Inferno (inoffizielles Dante-Audio) auf Debian 13.
#
#   bash inferno-installieren.sh                 Anschluss automatisch erkennen
#   bash inferno-installieren.sh enp1s0          Anschluss selbst angeben
#   bash inferno-installieren.sh --entfernen     wieder entfernen
#   bash inferno-installieren.sh --hilfe
#
# Als normaler Benutzer starten, nicht mit sudo davor.
set -euo pipefail

KANAELE=8
LATENZ_NS=10000000        # 10 ms
GERAETENAME="${GERAETENAME:-}"   # Name im Dante-Netz; leer: Inferno-<MAC-Adresse des Anschlusses>

# Feste Staende, damit spaetere Aenderungen am Projekt nichts kaputt machen.
INFERNO_URL="https://github.com/teodly/inferno.git"
INFERNO_STAND="9767558e0905c9e9c960f5a60e050fbdc38300b7"
STATIME_URL="https://github.com/teodly/statime.git"
STATIME_STAND="244f20a56c173b1881f2e5e83652bb8b8209b2ab"

QUELLEN="$HOME/inferno-quellen"
KONFIG_ORDNER="/etc/inferno"
ALSA_KONFIG="/etc/alsa/conf.d/60-inferno.conf"
DIENST="inferno-uhr.service"
DIENST_DATEI="/etc/systemd/system/$DIENST"
STATIME_ZIEL="/usr/local/bin/statime-inferno"
PLUGIN="libasound_module_pcm_inferno.so"

schritt() { printf '\n==> %s\n' "$*"; }
fehler()  { printf '\nFEHLER: %s\n' "$*" >&2; exit 1; }
hilfe()   { sed -n '2,9s/^# \{0,1\}//p' "$0"; }

plugin_ordner() { echo "/usr/lib/$(gcc -print-multiarch)/alsa-lib"; }

hole_quellen() {  # URL STAND ORDNER
    if [ ! -d "$3/.git" ]; then
        git clone "$1" "$3"
    elif ! git -C "$3" cat-file -e "$2^{commit}" 2>/dev/null; then
        git -C "$3" fetch origin
    fi
    git -C "$3" checkout --quiet --force --detach "$2"
    git -C "$3" submodule update --init --recursive
}

entfernen() {
    schritt "Inferno entfernen"
    sudo systemctl disable --now "$DIENST" 2>/dev/null || true
    sudo rm -f "$DIENST_DATEI" "$STATIME_ZIEL" "$ALSA_KONFIG" "$KONFIG_ORDNER/statime.toml"
    sudo rmdir "$KONFIG_ORDNER" 2>/dev/null || true
    sudo rm -f /usr/lib/*/alsa-lib/"$PLUGIN"
    sudo systemctl daemon-reload
    echo "Fertig. Pakete, Rust und die Quellen in $QUELLEN bleiben erhalten."
}

ANSCHLUSS=""
AKTION="installieren"
[ $# -le 1 ] || { hilfe; fehler "Bitte hoechstens eine Angabe machen."; }
case "${1:-}" in
    "") ;;
    --hilfe|-h|--help) hilfe; exit 0 ;;
    --entfernen) AKTION="entfernen" ;;
    -*) hilfe; fehler "Unbekannte Option: $1" ;;
    *) ANSCHLUSS="$1" ;;
esac

[[ -z "$GERAETENAME" || "$GERAETENAME" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,29}[A-Za-z0-9])?$ ]] || fehler "GERAETENAME darf nur Buchstaben, Ziffern und Bindestriche haben, hoechstens 31 Zeichen."
[ "$(id -u)" -ne 0 ] || fehler "Bitte als normaler Benutzer starten, ohne sudo davor."
command -v sudo >/dev/null || fehler "sudo fehlt. Als root ausfuehren: apt install sudo && usermod -aG sudo $USER   Danach neu anmelden."

if [ "$AKTION" = "entfernen" ]; then
    entfernen
    exit 0
fi

[ -r /etc/debian_version ] || fehler "Dieses Skript ist fuer Debian gedacht."

if [ -z "$ANSCHLUSS" ]; then
    ANSCHLUSS="$(ip -4 route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n1)"
    [ -n "$ANSCHLUSS" ] || fehler "Kein Netzwerkanschluss mit Internet gefunden. Anzeigen mit: ip -br addr"
fi
[ -e "/sys/class/net/$ANSCHLUSS" ] || fehler "Den Anschluss '$ANSCHLUSS' gibt es nicht. Anzeigen mit: ip -br addr"
IP="$(ip -4 -o addr show dev "$ANSCHLUSS" scope global | awk '{sub(/\/.*/, "", $4); print $4; exit}')"
[ -n "$IP" ] || fehler "Der Anschluss '$ANSCHLUSS' hat keine IPv4-Adresse."
MAC="$(tr -d ':' < "/sys/class/net/$ANSCHLUSS/address")"
if [ -z "$GERAETENAME" ] && [ -r "$ALSA_KONFIG" ]; then    # schon eingerichtet: Namen behalten
    GERAETENAME="$(sed -n 's/^ *NAME "\(.*\)"$/\1/p' "$ALSA_KONFIG")"
fi
if [ -z "$GERAETENAME" ]; then
    GERAETENAME="Inferno-${MAC^^}"
fi
echo "Name im Dante-Netz: $GERAETENAME"
echo "Anschluss: $ANSCHLUSS ($IP), Kanaele: $KANAELE x $KANAELE"

schritt "1/6 Pakete installieren (fragt nach deinem Debian-Passwort)"
sudo apt-get update
sudo apt-get install -y build-essential pkg-config libasound2-dev alsa-utils git curl ca-certificates \
    python3 libwebrtc-audio-processing-1-3 dbus-user-session

schritt "2/6 Rust installieren"
export PATH="$HOME/.cargo/bin:$PATH"
if ! command -v rustup >/dev/null; then
    RUSTUP="$(mktemp)"
    curl --proto '=https' --tlsv1.2 -fsSL https://sh.rustup.rs -o "$RUSTUP"
    sh "$RUSTUP" -y --profile minimal
    rm -f "$RUSTUP"
fi
rustup toolchain install stable --profile minimal

schritt "3/6 Quellcode holen"
mkdir -p "$QUELLEN"
hole_quellen "$INFERNO_URL" "$INFERNO_STAND" "$QUELLEN/inferno"
hole_quellen "$STATIME_URL" "$STATIME_STAND" "$QUELLEN/statime"
# Statime berechnet seine Kennung auch dann, wenn eine eingetragen ist, und stuerzt bei MACs mancher VMs ab.
UHR_QUELLE="$QUELLEN/statime/statime-linux/src/main.rs"
sed -i 's/config\.identity\.unwrap_or(ClockIdentity(/config.identity.unwrap_or_else(|| ClockIdentity(/' "$UHR_QUELLE"
grep -q 'identity\.unwrap_or_else' "$UHR_QUELLE" || fehler "Die Korrektur der Dante-Uhr passt nicht mehr zum Quellcode."

schritt "4/6 Bauen (dauert einige Minuten)"
(cd "$QUELLEN/inferno" && cargo +stable build --release --locked -p alsa_pcm_inferno)
(cd "$QUELLEN/statime" && cargo +stable build --release --locked -p statime-linux --bin statime)

schritt "5/6 Einrichten"
sudo install -d "$(plugin_ordner)" "$KONFIG_ORDNER" "$(dirname "$ALSA_KONFIG")"
sudo install -m 644 "$QUELLEN/inferno/target/release/$PLUGIN" "$(plugin_ordner)/$PLUGIN"
sudo systemctl stop "$DIENST" 2>/dev/null || true
sudo install -m 755 "$QUELLEN/statime/target/release/statime" "$STATIME_ZIEL"

sudo tee "$KONFIG_ORDNER/statime.toml" >/dev/null <<TOML
loglevel = "info"
# Kennung der Uhr: MAC-Adresse. Ohne Angabe lehnt Statime die MAC mancher VMs ab.
identity = "${MAC}0000"
sdo-id = 0
domain = 0
priority1 = 251
virtual-system-clock = true
virtual-system-clock-base = "monotonic_raw"
usrvclock-export = true

[[port]]
interface = "$ANSCHLUSS"
network-mode = "ipv4"
hardware-clock = "none"
protocol-version = "PTPv1"
TOML

sudo tee "$ALSA_KONFIG" >/dev/null <<ALSA
pcm.inferno {
    type inferno
    NAME "$GERAETENAME"
    BIND_IP "$ANSCHLUSS"
    SAMPLE_RATE "48000"
    RX_CHANNELS "$KANAELE"
    TX_CHANNELS "$KANAELE"
    RX_LATENCY_NS "$LATENZ_NS"
    TX_LATENCY_NS "$LATENZ_NS"
    hint {
        show on
        description "Inferno (Dante) $KANAELE x $KANAELE"
    }
}
ALSA

sudo tee "$DIENST_DATEI" >/dev/null <<UNIT
[Unit]
Description=Inferno: Dante-Uhr (Statime, PTPv1)
Wants=network-online.target
After=network-online.target

[Service]
ExecStart=$STATIME_ZIEL -c $KONFIG_ORDNER/statime.toml
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable "$DIENST"
sudo systemctl restart "$DIENST"

schritt "6/6 Pruefen"
sleep 5
systemctl is-active --quiet "$DIENST" || {
    sudo journalctl -u "$DIENST" -n 30 --no-pager
    fehler "Der Uhr-Dienst laeuft nicht. Bitte die Zeilen oben schicken."
}
aplay -L | grep -x inferno >/dev/null || fehler "Das Audiogeraet 'inferno' taucht in ALSA nicht auf."

cat <<ENDE

FERTIG: Inferno ist gebaut und eingerichtet, der Uhr-Dienst laeuft.

Das Geraet erscheint nur im Dante Controller, solange ein Programm es benutzt.
Zum Testen diesen Befehl laufen lassen (Stopp mit Strg+C):

  arecord -D inferno -f S32_LE -r 48000 -c $KANAELE /dev/null

Dann im Dante Controller nach "$GERAETENAME" suchen.
ENDE
