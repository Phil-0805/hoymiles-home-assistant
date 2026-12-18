# Geräte prüfen und Probleme eingrenzen

## Nach einem Update

- Home Assistant neu starten und die vorhandene Integration behalten.
- Prüfen, ob Entitäten, eigene Namen, deaktivierte Entitäten und Verlauf erhalten sind.
- Unter **Konfigurieren** die tatsächliche Zeitzone der Anlage einstellen.
- Optionale Wechselrichterwerte und Batterietemperaturen bei Bedarf aktivieren. Bis zum ersten Abruf können sie unbekannt sein; diese Abfragen laufen alle fünf Minuten.

## Geräteabnahme für v0.6.2b19

Auf einer Testinstallation mit der zu prüfenden Version beginnen. Pro Ergebnis
Kontoprofil, Gerätemodell, Firmware, HA-Version und Build festhalten. Pro Fall
`bestanden`, `abweichend` oder `nicht getestet` angeben.

| Aufbau | Prüfung | Erwartung |
| --- | --- | --- |
| Home mit unterstütztem Wechselrichter | Ausgangsleistung in App und HA vergleichen. Bei freigegebener Steuerung einen Wert innerhalb der frisch gemeldeten Grenzen setzen, rücklesen und den Ausgangswert wiederherstellen. Ein- und Mehrphasenanlage separat erfassen. | Gesamtwert und freigegebene Grenzen stimmen überein. Bei Mehrphasenanlagen bleiben die übrigen Phasenwerte erhalten. |
| Home mit Batterie | Beide Lade- und Entladegrenzen vergleichen. Bei freigegebener Steuerung jeweils einen zulässigen Wert ändern und den Ausgangswert wiederherstellen. | Der andere Grenzwert bleibt erhalten. Bei einem unklaren Ergebnis zuerst die App aktualisieren und den Stand prüfen. |
| Home mit Licht/Display | Aktuelle Werte vergleichen. Bei freigegebener Steuerung eine Einstellung ändern, rücklesen und wiederherstellen. | App und HA zeigen denselben Wert. Die anderen Einstellungen bleiben erhalten. |
| Enduser | Eine natürlich auftretende Live-Wartephase beobachten und den Zeitpunkt der Rückkehr festhalten. | Live-Messwerte werden während der Lücke als unverfügbar angezeigt, Stationssummen laufen weiter und während der Lücke kommt keine geschätzte Batterieenergie hinzu. |
| Installer oder Enduser | Anlage nach Neustart öffnen und Entitäten prüfen. | Messwerte erscheinen für unterstützte Anlagen. Steuerungen für Home-Geräte werden nicht angeboten. |

Der Vergleich prüft das beobachtete Verhalten des jeweiligen Aufbaus. Das
Rücklesen einer Leistungsgrenze bestätigt den Einstellwert. Für Aussagen über
die physische Leistung sind separate Messungen erforderlich.

## PV und Verbrauch

Bei Tageslicht die Werte in Home Assistant zeitgleich mit der S-Miles-Home-App vergleichen. Am Sensor **PV-Leistung** stehen die Attribute `pv`, `pv2` und die verwendete Quelle.

Unter **Einstellungen → Geräte & Dienste → Hoymiles S-Miles Home → Konfigurieren** lässt sich die **Quelle der PV-Leistung** auswählen:

- **Automatisch:** `pv2`, falls verfügbar, sonst `pv`. Null ist ein gültiger Wert.
- **pv / pv2:** Nur das ausgewählte Feld; fehlt es, bleibt der Messwert unbekannt.

Eine andere Quelle nur anhand des App-Vergleichs wählen. Die Felder werden nicht addiert. Fehlende Verbrauchswerte lassen sich mit dieser PV-Option nicht korrigieren; die Cloud muss passende Lastwerte liefern.

Beim gemeldeten **4020-X-Aufbau** bestätigt der Nutzer passende PV-Werte mit
der Quelle `pv`; `pv2` entspricht laut seiner Beobachtung dem externen
Wechselrichter. Das ist keine allgemeine Feldzuordnung für alle Anlagen. Er
bestätigt außerdem Temperaturen, `brs` 0/1/2 als Leerlauf/Laden/Entladen und
Batteriebefehle unter 0.5.1. Eine gesonderte Bestätigung der Verbrauchswerte fehlt.
Die maximale Leistungseinstellung wird auf diesem Einstellungsweg nicht
bereitgestellt: [Issue #9](https://github.com/Phil-0805/hoymiles-home-assistant/issues/9).

## Batterie und weitere Messwerte

- **Batterieeinstellungen aktualisieren** liest Einstellungen erneut und sendet keinen Steuerbefehl. Zwischen manuellen Aktualisierungen mindestens 30 Sekunden warten.
- Modus oder Reserve-SOC nur bewusst ändern, ohne gleichzeitig in der App zu bearbeiten. Anschließend Modus, SOC-Grenzen und gespeicherten Zeitplan in der App kontrollieren. Bei einem unklaren Ergebnis zuerst dort den tatsächlichen Zustand prüfen.
- Temperaturen und Batterierichtung mit der App vergleichen. Fehlende Messwerte sind nicht gleich null. Unbekannte Rohcodes werden nicht als bestätigte Betriebszustände interpretiert.
- Nach einem Netz-/Cloud-Ausfall prüfen, ob die Werte selbstständig wiederkehren. Berechnete Energie kann während des Ausfalls Lücken haben.

Batterietemperaturen und normale PV-Eingangsdiagramme verwenden das Alter der Cloud-Antwort; wiederholt gelieferte alte Messungen lassen sich damit nicht sicher erkennen. Zusätzliche Wechselrichterwerte behalten ihren eigenen Hersteller-Messzeitpunkt.

## Ein Problem melden

Integrationsversion, Home-Assistant-Version, Geräte-/Wechselrichtermodell und eine kurze Fehlerbeschreibung angeben. Bei Messwertabweichungen den Zeitpunkt, die Anlagenzeitzone und den zeitgleichen App-Vergleich ergänzen. Die Integrationsdiagnose kann ebenfalls helfen.

Keine Passwörter, Tokens, signierten URLs, Seriennummern oder ungeschwärzten privaten Screenshots veröffentlichen.
