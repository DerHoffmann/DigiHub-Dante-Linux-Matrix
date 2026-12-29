# API

Damit steuern andere Programme den Mischer, z. B. Bitfocus Companion (Stream Deck), Home Assistant oder eigene Skripte.

- Adresse: `http://<IP-des-Mischers>:8080`
- Zugriff nur aus demselben Netz und über die IP-Adresse, ohne Passwort
- Zum **Ändern** immer den Header `X-Mischer: 1` mitschicken
- Daten sind JSON

## Zustand lesen

```bash
curl http://192.168.1.50:8080/api/v1/busse
```

```json
{
  "laeuft": true,
  "busse": [
    {
      "bus": 1, "name": "Teams", "lautstaerke": 0.0, "mute": false,
      "echofilter": false, "rauschfilter": false, "eq": false, "eq_ausgang": false,
      "hoert": [2, 3], "pegel_kommt": -18.2, "pegel_geht": -12.5
    }
  ]
}
```

Bei einem freien Bus ist `name` leer (`null`). Pegel sind in dBFS, `null` heißt kein Ton.

## Einen Bus ändern

`POST /api/v1/bus/1` bis `/api/v1/bus/4`

```bash
curl -H "X-Mischer: 1" -d '{"mute": "wechseln"}' http://192.168.1.50:8080/api/v1/bus/1
curl -H "X-Mischer: 1" -d '{"lautstaerke": -6, "rauschfilter": true}' http://192.168.1.50:8080/api/v1/bus/2
```

| Feld | Werte |
|---|---|
| `lautstaerke` | −60 bis +10 (dB) |
| `mute`, `echofilter`, `rauschfilter`, `eq`, `eq_ausgang` | `true`, `false` oder `"wechseln"` |
| `hoert` | Liste der Busse, die dieser Bus hören soll, z. B. `[2, 3]` |

## Alle Busse auf einmal

```bash
curl -H "X-Mischer: 1" -d '{"mute": true}' http://192.168.1.50:8080/api/v1/alle
```

## Antworten

| Code | Bedeutung |
|---|---|
| 200 | erledigt, Antwort ist der neue Zustand |
| 400 | falscher Wert, Grund steht in `fehler`; es wurde nichts geändert |
| 403 | Header fehlt, anderes Netz oder Aufruf über einen Namen statt der IP |
| 404 | diesen Weg oder Bus gibt es nicht |

## Beispiel: Mute-Taste im Stream Deck

In Companion eine Verbindung **Generic HTTP** anlegen und einer Taste einen POST-Befehl geben:

- URL: `http://192.168.1.50:8080/api/v1/bus/1`
- Body: `{"mute": "wechseln"}`
- Header: `{"X-Mischer": "1"}`
