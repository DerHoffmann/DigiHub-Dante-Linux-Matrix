# DigiHub-Dante-Linux-Matrix

[![Test](https://github.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/actions/workflows/test.yml/badge.svg)](https://github.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/actions/workflows/test.yml)
[![Installation](https://github.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/actions/workflows/installation.yml/badge.svg)](https://github.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/actions/workflows/installation.yml)

Audio-Mischer für Dante-Netze unter Linux, bedient im Browser. Geräte im Netz anklicken, und jeder hört alle anderen, aber nicht sich selbst (N-1).

Dante läuft hier über das inoffizielle Projekt [Inferno](https://github.com/teodly/inferno). Dieses Projekt gehört nicht zu Audinate und wird von Audinate nicht unterstützt. Dante ist eine Marke von Audinate.

## Funktionen

- **Main:** alle Busse als Mischpult auf einen Blick, mit Pegeln, Lautstärke, Mute und Warnungen, auch fürs Handy
- **Clients:** alle Dante-Geräte im Netz sehen und per Klick verbinden, bis zu 4 Stereo-Plätze, mit Lautstärke, Mute und Live-Pegel
- **Calls:** pro Bus ein Rückkanal und ein Sendekanal, frei wählbar, auch mehrere Calls auf einem PC; N-1 stellt sich selbst ein
- **Master:** Haupt-Eingang und Haupt-Lautsprecher frei wählbar, auch auf verschiedenen Geräten; belegt einen der 4 Plätze
- **Filter:** Echofilter (WebRTC AEC) und Rauschfilter (RNNoise, nur für Sprache)
- **EQ:** 16 Bänder parametrisch für Eingang und Ausgang, mit High Pass, Low Shelf, High Shelf und Live-RTA
- **API:** Busse per HTTP steuern, z. B. mit Stream Deck oder eigenen Programmen
- **Matrix:** 8 × 8 mit Lautstärke je Verbindung und Warnung vor Rückkopplung
- **Statistik:** Laufzeit, Aussetzer, Pakete und CPU

## Voraussetzungen

- Debian 13 auf einem PC (x86-64 mit AVX2) oder in einer virtuellen Maschine
- Kabel-LAN im selben Netz wie die Dante-Geräte
- mindestens ein weiteres Dante-Gerät im Netz, das den Takt vorgibt (Inferno kann das nicht selbst)

## Installation

1. [Debian 13](https://www.debian.org/distrib/) auf dem PC installieren, dabei das **Root-Passwort leer lassen**.
2. Als normaler Benutzer anmelden und diesen Befehl ausführen:

```bash
wget -qO- https://raw.githubusercontent.com/DerHoffmann/DigiHub-Dante-Linux-Matrix/main/setup.sh | bash
```

Der Befehl geht nur, wenn dieses GitHub-Projekt öffentlich ist. Ist es privat, stehen die Schritte im **[Linux-Setup](docs/LINUX.md)**.

Das Skript installiert Inferno, die Dante-Uhr und den Mischer und startet alles künftig mit dem Rechner. Am Ende zeigt es die Adresse für den Browser. Nochmal ausführen aktualisiert alles.

Statt eines eigenen PCs geht unter Windows auch eine Hyper-V-VM (PowerShell als Administrator, `Ethernet` durch den eigenen Anschluss ersetzen):

```powershell
.\vm-erstellen.ps1 -Iso C:\Pfad\debian.iso -Anschluss "Ethernet"
```

## Bedienung

Schritt für Schritt: **[Anleitung](docs/ANLEITUNG.md)**. Von außen steuern: **[API](docs/API.md)**

| Befehl | Wirkung |
|---|---|
| `bash mischer/mischer.sh start` | starten |
| `bash mischer/mischer.sh stop` | anhalten bis zum nächsten Rechnerstart |
| `bash mischer/mischer.sh neustart` | neu starten |
| `bash mischer/mischer.sh status` | Zustand anzeigen |
| `bash mischer/mischer.sh name` | Dante-Namen auf `Inferno-<MAC-Adresse>` setzen |
| `bash mischer/mischer.sh log` | letzte Meldungen anzeigen |

## Sicherheit

Die Weboberfläche hat **kein Passwort**. Sie antwortet nur Geräten aus dem eigenen Netz, aber jeder dort kann den Mischer bedienen. Port 8080 nicht ins Internet freigeben.

## Grenzen

- 8 Ein- und 8 Ausgänge, 48 kHz
- Der Mischer puffert etwa 40 ms, dazu kommt die Dante-Latenz.
- Der Echofilter ist mit simuliertem Echo getestet, noch nicht mit echtem Mikrofon und Lautsprecher.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `mischer/mischer.c` | Ton: Filter, EQ, Matrix, Pegel |
| `mischer/server.py` | Webserver und Einstellungen |
| `mischer/dante.py` | Geräte finden und verbinden |
| `mischer/index.html` | Weboberfläche |
| `setup.sh` | alles auf einmal einrichten |
| `docs/` | Anleitung, API und Linux-Setup |
| `tests/` | Tests, laufen bei jeder Änderung auf GitHub |
