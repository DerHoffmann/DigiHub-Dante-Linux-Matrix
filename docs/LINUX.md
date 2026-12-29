# Setup auf einem echten Linux-Rechner

## Was du brauchst

- PC mit 64-Bit-Prozessor und AVX2 (Intel ab etwa 2013, AMD ab etwa 2015), 4 GB RAM. Ein Raspberry Pi geht nicht.
- **Kabel-LAN** im selben Netz wie die Dante-Geräte, kein WLAN
- **Mindestens ein weiteres Dante-Gerät** im Netz, das den Takt vorgibt. Ohne Takt bleibt der Mischer stumm.
- [Debian 13](https://www.debian.org/distrib/), 64 Bit (amd64)

## 1. Debian installieren

1. Debian mit einem USB-Stick installieren.
2. Beim **Root-Passwort das Feld leer lassen**. Dann darf dein Benutzer `sudo` benutzen.
3. Bei der Softwareauswahl reichen **SSH-Server** und **Standard-Systemwerkzeuge**. Eine grafische Oberfläche ist nicht nötig.

## 2. Alles installieren

Als normaler Benutzer anmelden, direkt am PC oder per SSH.

**GitHub-Projekt öffentlich:** ein Befehl genügt.

```bash
wget -qO- https://raw.githubusercontent.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/main/setup.sh | bash
```

**GitHub-Projekt privat:** einmal bei GitHub anmelden, dann installieren.

```bash
sudo apt update && sudo apt install -y git gh
gh auth login
gh repo clone DerHoffmann/DigiHub-Dante-Linux-Matrix
bash DigiHub-Dante-Linux-Matrix/setup.sh
```

Das dauert einige Minuten und fragt nach deinem Passwort. Den Netzwerkanschluss findet das Skript selbst.

Hat der Rechner mehrere Anschlüsse, kannst du ihn angeben. Es muss der Anschluss mit der Standardroute sein, denn darüber bestimmt der Mischer seine Adresse:

```bash
ip -br addr
bash DigiHub-Dante-Linux-Matrix/setup.sh enp1s0
```

Danach `http://<IP-des-Rechners>:8080` öffnen. Ab jetzt startet alles mit dem Rechner.

### Name im Dante Controller

Der Mischer heißt dort automatisch `Inferno-` plus die MAC-Adresse des Netzwerkanschlusses, z. B. `Inferno-A1B2C3D4E5F6`. So lassen sich mehrere Linux-Rechner unterscheiden. Die MAC-Adresse steht auch hier:

```bash
ip -br link
```

Später umbenennen geht mit dem ersten Befehl, zurück auf die MAC-Adresse mit dem zweiten. Geräte, die den Mischer empfangen und gerade eingeschaltet sind, stellt er dabei mit um:

```bash
bash mischer/mischer.sh name Studio-1
bash mischer/mischer.sh name
```

## 3. Von der VM umziehen

1. In der VM den Mischer anhalten und seinen Autostart ausschalten:
   ```bash
   systemctl --user disable --now inferno-mischer
   ```
2. Auf dem neuen Rechner die Busse unter **Calls** oder **Clients** neu anlegen. Lautstärken und Dante-Verbindungen gehören zum Namen des Mischers und müssen neu gesetzt werden.

## 4. Für den Dauerbetrieb

- Dem Rechner im Router eine **feste IP-Adresse** geben.
- Im BIOS „Nach Stromausfall einschalten“ aktivieren.
- Mit grafischer Oberfläche den Ruhezustand abschalten:
  ```bash
  sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
  ```

## Aktualisieren

```bash
cd ~/DigiHub-Dante-Linux-Matrix && git pull && bash setup.sh
```

Einstellungen und Dante-Name bleiben erhalten. Der Ton ist dabei kurz weg.

## Wenn etwas nicht klappt

Zuerst alles auf einmal prüfen:

```bash
bash ~/DigiHub-Dante-Linux-Matrix/tests/installation-pruefen.sh
```

| Problem | Prüfen |
|---|---|
| Seite öffnet nicht | `bash mischer/mischer.sh status` und `bash mischer/mischer.sh log` |
| „Kein Ton. Dante-Uhr fehlt“ | Ist ein anderes Dante-Gerät an, das den Takt vorgibt (im Dante Controller „Leader“)? Dann `systemctl status inferno-uhr` |
| Keine Dante-Geräte zu sehen | LAN-Kabel, gleiches Netz, richtiger Anschluss in `/etc/inferno/statime.toml` |
| Firewall aktiv | Dante, PTP und Port 8080 aus dem eigenen Netz erlauben |
