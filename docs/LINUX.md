# Setup auf einem echten Linux-Rechner

## Was du brauchst

- PC mit 64-Bit-Prozessor und AVX2 (Intel ab etwa 2013, AMD ab etwa 2015), 4 GB RAM. Ein Raspberry Pi geht nicht.
- **Kabel-LAN** im selben Netz wie die Dante-Geräte, kein WLAN
- [Debian 13](https://www.debian.org/distrib/), 64 Bit (amd64)

## 1. Debian installieren

1. Debian mit einem USB-Stick installieren.
2. Beim **Root-Passwort das Feld leer lassen**. Dann darf dein Benutzer `sudo` benutzen.
3. Bei der Softwareauswahl reichen **SSH-Server** und **Standard-Systemwerkzeuge**. Eine grafische Oberfläche ist nicht nötig.

## 2. Projekt holen

Ist das GitHub-Projekt privat, musst du dich einmal anmelden:

```bash
sudo apt update && sudo apt install -y git gh
gh auth login
gh repo clone DerHoffmann/DigiHub-Dante-Linux-Matrix
cd DigiHub-Dante-Linux-Matrix
```

## 3. Einrichten

```bash
bash setup.sh
```

Das dauert einige Minuten und fragt nach deinem Passwort. Den Netzwerkanschluss findet das Skript selbst. Hat der Rechner mehrere, gib ihn an. Er muss auch der Anschluss mit der Standardroute sein, denn darüber bestimmt der Mischer seine Adresse:

```bash
ip -br addr
bash setup.sh enp1s0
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

## 4. Von der VM umziehen

1. In der VM den Mischer anhalten und seinen Autostart ausschalten:
   ```bash
   systemctl --user disable --now inferno-mischer
   ```
2. Auf dem neuen Rechner die Busse unter **Calls** oder **Clients** neu anlegen. Lautstärken und Dante-Verbindungen gehören zum Namen des Mischers und müssen neu gesetzt werden.

## 5. Für den Dauerbetrieb

- Dem Rechner im Router eine **feste IP-Adresse** geben.
- Im BIOS „Nach Stromausfall einschalten“ aktivieren.
- Mit grafischer Oberfläche den Ruhezustand abschalten:
  ```bash
  sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
  ```

## Aktualisieren

```bash
cd DigiHub-Dante-Linux-Matrix
git pull
bash mischer/bauen.sh
bash mischer/mischer.sh neustart
```

## Wenn etwas nicht klappt

| Problem | Prüfen |
|---|---|
| Seite öffnet nicht | `bash mischer/mischer.sh status` und `bash mischer/mischer.sh log` |
| „Kein Ton. Dante-Uhr fehlt“ | `systemctl status inferno-uhr` |
| Keine Dante-Geräte zu sehen | LAN-Kabel, gleiches Netz, richtiger Anschluss in `/etc/inferno/statime.toml` |
| Firewall aktiv | Dante, PTP und Port 8080 aus dem eigenen Netz erlauben |
