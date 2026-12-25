# Beobachten und Lernen

## Einrichtung

Die beiden Bereiche sind unabhängig konfigurierbar. Der erste hat zwei Innengeräte mit gemeinsamem Raumziel, der zweite eines mit eigenem Ziel. Die Namen können frei gewählt werden. Es werden nur die zugeordneten Entitäten in den lokalen Verlauf übernommen.

| Feld | Bedeutung |
| --- | --- |
| Raumtemperatur | Externer Temperaturfühler je Bereich, Einheit °C |
| Raumziel | Zahlenhelfer oder Sensor mit der Komforttemperatur in °C |
| Außenfühler | Optionaler Temperatursensor in °C. Er ermöglicht die Auswertung nach Außentemperatur |
| Freigabe | Optionaler Schalter. Bei Zuordnung werden nur Zeitpunkte mit Zustand `on` als Heizphase gewertet |
| Booster | Optional. Zustand `on` erhöht das Ziel beim ersten Gerät um 0,5 K |
| Meldeintervall | Sekunden für regelmäßig meldende Fühler, 0 für automatische Schätzung aus den Abständen zwischen Wertänderungen |
| Trend nach Pause zurücksetzen | Maximale Lücke in Minuten. Danach startet die Trendbildung neu |
| Innengerät | Lokale `climate`-Entität mit `temperature`, optional `current_temperature`, `hvac_action` und `fan_mode`. Betriebsart für die Auswertung ist `heat` |
| Eigener Raumfühler | Optionaler Ersatz für den Bereichsfühler. Ohne zweiten Fühler bleibt der individuelle Fühlerabstand des zweiten Geräts offen |
| Hintergrundlernen | Je Bereich pausierbar. Der letzte Stand bleibt bis zu einer Profiländerung verfügbar |

Der Raumfühler sollte außerhalb des direkten Luftstroms platziert sein. Eine programmierbare Sendefrequenz kann hier eingetragen werden. Die App programmiert keinen Sensor um. Bei einem ereignisgesteuerten Fühler zunächst 0 verwenden und die im Verlauf angezeigten Abstände prüfen. Eine lange Pause kann auch für eine konstante Temperatur stehen.

## Daten und Aktualisierung

Der Dienst läuft auch bei geschlossener Oberfläche. Er fragt alle fünf Minuten mit Überlappung neue Recorder-Werte ab. Beim ersten Start nach der Einrichtung lädt er etwa zwei Tage. Eine Zeitbereichsabfrage kann ältere Daten nachladen. Zuerst muss Home Assistant die Daten noch im Recorder haben. Die App bindet in dieser Version keine externe InfluxDB an. Das Zeitfenster umfasst höchstens 14 Tage aus den letzten 90 Tagen. Fehlende ältere Rohwerte lassen sich aus Stundenstatistiken nicht rekonstruieren.

Die lokale SQLite-Ablage entfernt bei Abrufen Einträge älter als 90 Tage. Das Hintergrundmodell wird aus bis zu sieben Tagen lokal vorhandener Daten neu berechnet. Bei weniger als drei gültigen Messpunkten bleibt das letzte vorhandene Profil erhalten. Die Zeit des Hintergrundprofils wird bei Auswahl eingeblendet. Das Pausieren des Lernens stoppt die Modellaktualisierung, die Verlaufserfassung bleibt aktiv. Eine Änderung der Zuordnung oder Parameter verwirft den Modellstand des geänderten Bereichs. Der lokale Ereignisspeicher bleibt erhalten. Zum Beenden genügt es, die App zu stoppen. Die vorhandenen Heizungsautomationen laufen unverändert weiter.

## Was die Karten zeigen

Alle Zeiten werden in der lokalen Zeitzone des Browsers angezeigt. Jede Änderung des Raumfühlers wird mit dem letzten bekannten Ziel, Außenwert und Gerätezustand zusammengeführt. Gleichbleibende Werte werden nicht mehrfach als Temperaturmessung gezählt. Der Recorder kann am Beginn einer Abfrage einen Startzustand liefern. Dieser ist keine Garantie für einen neuen Funkbericht. Die mittlere absolute Abweichung gewichtet gültige Messpunkte gleich und kann von einer zeitgewichteten Auswertung abweichen.

Für die Kennwerte gelten folgende Regeln.

- Nur plausible Raumwerte in Heizphasen gehen ein. Ein Wechsel von Modus, Lüfter, Ziel oder Freigabe unterbricht ein Lernfenster. Unverfügbare Daten und lange Pausen trennen die Zeitabschnitte.
- Das minimale Lernfenster beträgt zwei typische Meldeabstände, begrenzt auf 10 bis 45 Minuten. Fühlerdaten werden dafür nicht künstlich hochgerechnet.
- Die Fühlerdifferenz ist die Geräteinnentemperatur abzüglich Raumtemperatur. Unterhalb des Komfortbands wird sie getrennt ausgewertet. Das zweite Gerät benötigt hierfür einen eigenen Raumfühler.
- Die Aufheizrate ist der Median positiver Anstiege bis 5 K/h in getrennten Zeitfenstern mit anfänglichem Rückstand. Anstiege bis und über 3 °C Außenwert sind separat sichtbar. Diese Rate beschreibt beobachtete Phasen einschließlich fremder Wärmequellen.
- Beim Halten müssen beide Endpunkte im Band liegen. Die Drift darf 0,4 K/h nicht überschreiten und das Geräteziel muss im Fenster unverändert bleiben.
- Ein Median beschreibt die Mitte. Die grüne Spanne zeigt den Bereich zwischen dem 25. und 75. Perzentil, also die mittleren 50 %. Ab drei passenden Beobachtungen wird der Kennwert im Test berücksichtigt. Das ist eine Einstiegsschwelle, keine statistische Absicherung.

## Grenzen der Simulation

Die Simulation verwendet den realen Verlauf als feste Eingabe. Sie projiziert den gemessenen Trend über die eingestellte Vorausschau. Bei positivem Trend und ausreichenden Daten fließt zu einem Viertel die typische Aufheizrate ein. Das Modell korrigiert das Raumziel mit dem gelernten Halteversatz, dem gewichteten zukünftigen Raumfehler und einer auf ±0,4 K begrenzten Korrektur des Fühlerabstands. Der Vorschlag wird auf ganze Grad gerundet und bei normaler Nachregelung schrittweise verändert. Innerhalb des Bands, nach Pausen oder während der Mindestwartezeit kann er beim letzten Wert bleiben.

Das Gerät wird niemals angesteuert. Es werden keine alternativen Raumtemperaturen oder Einsparungen behauptet. Die Stellvorschläge werden nur bei neuen Raumpunkten berechnet. Die gemeldeten Wechsel zählen dagegen alle im Verlauf sichtbaren Zieländerungen während des Heizmodus. Unterschiedliche Abtastraten beeinflussen diesen Vergleich. Ein Modell aus dem gewählten Zeitraum kann spätere Messungen desselben Zeitraums enthalten. Für eine unabhängige Prüfung zuerst das Hintergrundprofil pausieren und anschließend einen späteren Zeitraum auswählen.

## Optionale Verdichterdiagnose

Die Voreinstellung ist Aus. Die Betriebsmeldung fasst bei gleicher Außengerätbezeichnung die Heiz- oder Kühlaktivität aller zugeordneten Innengeräte zusammen. Eine solche Meldung ist ein Indiz und kein bestätigter Verdichterlauf. Bei Leistungs- oder Frequenzdaten dieselbe physische Quelle pro Außengerät konfigurieren. Die Einschaltschwelle ist bei Leistung immer in Watt, auch bei einer Quelle in kW. Bei Frequenz ist sie in Hz einzutragen. Die Ausschaltschwelle beträgt 80 % der Einschaltschwelle. Die Zeit nach dem maximalen Signalalter gilt als unbekannt. Das Minutenraster kann kurze Zyklen übersehen. Ein Übergang aus unbekanntem Zustand zählt nicht als neuer Start. Bei gemeinsamer Quelle die Werte je Außengerät nur einmal auswerten. Diese Kennzahlen dienen vorerst ausschließlich der Diagnose.

## Privatsphäre

Die Einrichtung enthält keine Zugangsdaten. Die App nutzt den internen Supervisor-Zugang nur für GET-Abfragen. Die App-Daten und eventuell darin enthaltene private Sensorbezeichnungen können Teil eines Home-Assistant-Backups sein. Profile nur an vertrauenswürdigen Orten aufbewahren.
