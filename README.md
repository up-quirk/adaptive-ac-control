# Adaptive AC Control

**Version 0.1.0 · Passive Auswertung für Home Assistant OS**

Diese eigenständige Python-App beobachtet Luft-Luft-Wärmepumpen mit lokalem `climate`-Gerät, einem externen Raumfühler und einem getrennten Raumziel. Sie zeichnet die Unterschiede zwischen Gerät und Raum nach, lernt aus den bisherigen Heizphasen und stellt alternative Sollwertfolgen dar. Die bestehende Regelung bleibt aktiv. Es gibt keine Funktion zum Schalten oder Verstellen von Geräten.

## Einstieg

1. In Home Assistant unter Einstellungen → Apps den App-Store öffnen. Unter Repositories die URL `https://github.com/up-quirk/adaptive-ac-control` hinzufügen. Alternativ aus dem Quellpaket den Ordner `adaptive_ac_control` direkt unter `/addons/` ablegen und nach lokalen Apps suchen.
2. **Adaptive AC Control** installieren, starten und die Weboberfläche öffnen. Der Supervisor baut das Image lokal für aarch64 oder amd64. Der Erstbau benötigt Zugriff auf das Python-Basisimage.
3. Ohne zugeordnete Geräte zeigt die App deutlich gekennzeichnete synthetische Daten. Unter **Einstellungen** die Entitäten der beiden Bereiche wählen oder ein privates JSON-Profil importieren und lokal speichern.
4. Über **Verlauf laden** einen Zeitraum einlesen. Über **Lernbasis** zwischen dem ausgewählten Zeitraum, dem gespeicherten Hintergrundprofil und einem Vergleich ohne gelernte Parameter wechseln.

Die [Bedienungsanleitung](adaptive_ac_control/DOCS.md) erklärt Eingaben, Verfahren und Unsicherheiten.

## Lokale Demo für Entwicklung

Python 3.9 oder neuer genügt. Die Anwendung benötigt keine zusätzlichen Python-Pakete. Ohne Supervisor-Umgebung startet sie auf dem lokalen Rechner mit synthetischen Daten.

```sh
python3 adaptive_ac_control/app.py --port 8099
```

Danach [die lokale Demo](http://127.0.0.1:8099/) öffnen. Daten liegen lokal im Ordner `data/`. Ohne Home Assistant bleibt die Demo unabhängig von den hinterlegten Entitäten aktiv.

## Tests

```sh
python3 -B -m unittest discover -s tests -v
node --check adaptive_ac_control/web/ui.js
node tests/test_ui.js
```

Die Tests verwenden neutrale Messreihen und simulierte HTTP-Anfragen. Einen echten HA-Start, einen Docker-Build und einen Browser-Test im Ingress ersetzen sie nicht.

## Architektur und Datenschutz

- `app.py` liest über den festen Supervisor-Proxy ausschließlich die HA-Zustandsliste für die Entitätsauswahl und den Verlauf der zugeordneten Entitäten per GET. Kein Cloud-Dienst, keine Telemetrie, keine externen Skripte oder Fonts.
- Der Supervisor stellt über `homeassistant_api` technisch einen weitreichend berechtigten Zugang bereit. Die Beschränkung auf Lesen erfolgt im Anwendungscode. Das Token bleibt serverseitig. Der Webserver akzeptiert im App-Betrieb nur den Ingress-Proxy.
- `model.py` bildet getrennte Messreihen, Zeitfenster und robuste Kennwerte. `web/` berechnet die interaktive Simulation im Browser.
- Lokale POST-Anfragen speichern nur App-Einstellungen oder lösen eine Auswertung aus. Der Lerndienst speichert Messwerte, Profile und Zeitpunkte im privaten App-Verzeichnis `/data`.
- Exporte, Diagnosebilder und Datenbanken können private Informationen enthalten. Diese Dateien außerhalb des Repositories aufbewahren. Die App hat keine automatische Veröffentlichung.

## Technische Referenzen

[App-Repositories](https://contributors.home-assistant.io/apps/guides/repository/) · [Ingress](https://contributors.home-assistant.io/apps/guides/ingress/) · [Core-Zugriff](https://contributors.home-assistant.io/apps/guides/communication/) · [REST API](https://contributors.home-assistant.io/core/internals/rest-api/)
