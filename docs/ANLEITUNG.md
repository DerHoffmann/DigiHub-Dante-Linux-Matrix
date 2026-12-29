# Anleitung: Calls verbinden

Ziel: Mehrere Calls hören sich gegenseitig, aber **keiner hört sich selbst**. Das heißt N-1 oder Mix-Minus.

## So hängt es zusammen

Jeder Call bekommt einen **Bus** mit zwei Wegen:

- **Rückkanal:** der Ton, der vom Call kommt
- **Sendekanal:** der Mix, der zum Call geht, ohne seine eigene Stimme

```mermaid
flowchart LR
  A1[Call 1] -- Rückkanal --> M((Mischer))
  A2[Call 2] -- Rückkanal --> M
  A3[Call 3] -- Rückkanal --> M
  M -- "Sendekanal: 2 + 3" --> B1[Call 1]
  M -- "Sendekanal: 1 + 3" --> B2[Call 2]
  M -- "Sendekanal: 1 + 2" --> B3[Call 3]
```

| Bus | Eingang am Mischer | Ausgang am Mischer | Im Sendekanal zu hören |
|---|---|---|---|
| Bus 1 | RX 1/2 | TX 1/2 | alle außer Bus 1 |
| Bus 2 | RX 3/4 | TX 3/4 | alle außer Bus 2 |
| Bus 3 | RX 5/6 | TX 5/6 | alle außer Bus 3 |
| Bus 4 | RX 7/8 | TX 7/8 | alle außer Bus 4 |

Es gibt 4 Busse. Clients, Calls und der Master teilen sie sich.

## Calls einrichten

1. Im Browser `http://<IP-des-Mischers>:8080` öffnen und auf **Calls** klicken.
2. **Call hinzufügen** klicken. Wer will, gibt ihm einen Namen, z. B. „Teams“.
3. Beim **Rückkanal** das Gerät und die Kanäle wählen, auf denen der Call sendet.
4. Beim **Sendekanal** das Gerät und die Kanäle wählen, auf denen der Call empfängt.
5. Für jeden weiteren Call wiederholen, immer mit **eigenen Kanälen**.

N-1 stellt der Mischer dabei selbst ein. Unter jedem Bus steht, wen er hört. Steht dort „hört auch sich selbst“, hilft der Knopf **N-1 für alle herstellen**.

Empfängt ein Kanal schon etwas anderes, fragt der Mischer, bevor er die Verbindung ersetzt.

## Beispiel: zwei Calls auf einem Windows-PC

Der PC braucht dafür die Dante Virtual Soundcard im WDM-Modus. Windows zeigt dann Kanalpaare als einzelne Audiogeräte an. Je nach Version heißen sie etwas anders.

| | Call 1 (z. B. Teams) | Call 2 (z. B. Zoom) |
|---|---|---|
| **Lautsprecher** in der Call-App | DVS Transmit 1-2 | DVS Transmit 3-4 |
| **Mikrofon** in der Call-App | DVS Receive 1-2 | DVS Receive 3-4 |
| **Rückkanal** im Mischer | PC: 01 + 02 | PC: 03 + 04 |
| **Sendekanal** im Mischer | PC: 01 + 02 | PC: 03 + 04 |

Merksatz: Was die App als **Lautsprecher** ausgibt, ist der **Rückkanal**. Was sie als **Mikrofon** hört, ist der **Sendekanal**.

## Selbst mitsprechen

Eigenes Mikrofon und eigene Lautsprecher unter **Clients** als **Master-Eingang** und **Master-Lautsprecher** wählen. Alle Calls hören dann das Mikrofon, und auf dem Lautsprecher sind alle Calls zu hören. Der Master belegt einen Bus, daneben bleiben 3 Calls.

## Im Betrieb: die Main-Seite

**Main** zeigt alle 4 Busse nebeneinander:

- **Kommt:** Pegel des Tons, der vom Teilnehmer kommt
- **Vol:** seine Lautstärke für alle anderen, Doppelklick stellt 0 dB ein
- **Geht:** Pegel des Mixes, der zu ihm geht
- **Alle stumm:** schaltet alle Teilnehmer auf einmal stumm

Ein grüner Rand heißt verbunden. Bei einem roten Rand steht oben, was fehlt.

## Clients oder Calls?

- **Clients:** ein Gerät pro Teilnehmer. Ein Klick, immer Kanal 1 und 2.
- **Calls:** Kanäle frei wählen. Nötig, wenn mehrere Calls auf einem PC laufen.

Jeder Bus erscheint auch unter **Clients**. Dort sind Lautstärke, Mute, Echofilter, Rauschfilter und EQ.

## Klang einstellen

- **Echofilter:** einschalten, wenn von einem Teilnehmer Echo zurückkommt. Viele Call-Apps haben schon einen eigenen, dann reicht meistens einer.
- **Rauschfilter:** nur für Sprache, Musik klingt damit schlecht.
- **EQ:** High Pass gegen Rumpeln, Low Shelf für Tiefen, High Shelf für Höhen. **RTA einschalten** zeigt den Ton live nach dem EQ.

## Wenn etwas nicht klappt

| Problem | Lösung |
|---|---|
| Gerät fehlt in der Liste | Dante Virtual Soundcard starten und dort den richtigen Netzwerkanschluss wählen |
| Rückkanal zeigt „kein Ton“ | Lautsprecher in der Call-App prüfen und dort Ton abspielen |
| Call hört nichts | Mikrofon in der Call-App prüfen, dann den Pegel beim Sendekanal ansehen |
| Jemand hört sich selbst | **N-1 für alle herstellen** klicken und prüfen, ob jeder Call eigene Kanäle hat |
| Trotzdem Echo | Ein Teilnehmer hat das Mikrofon neben dem Lautsprecher: Echofilter bei ihm einschalten oder Kopfhörer nehmen |
| „Noch nicht verbunden“ | Die angezeigten Verbindungen im Dante Controller von Hand setzen |
| „Alle 4 Plätze sind belegt“ | Einen Bus entfernen |

## Sicherheit

Die Seite hat kein Passwort. Jeder im selben Netz kann den Mischer bedienen. Port 8080 nicht ins Internet freigeben.
