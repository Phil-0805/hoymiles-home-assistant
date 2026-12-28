# Hoymiles S-Miles Home für Home Assistant

[![HACS Default](https://img.shields.io/badge/Marketplace%20%7C%20HACS-Default-orange)](https://github.com/hacs/default/blob/master/integration)
[![Release](https://img.shields.io/github/v/release/Phil-0805/hoymiles-home-assistant)](https://github.com/Phil-0805/hoymiles-home-assistant/releases/latest)
[![Last commit](https://img.shields.io/github/last-commit/Phil-0805/hoymiles-home-assistant/main?label=last%20commit%20%28main%29)](https://github.com/Phil-0805/hoymiles-home-assistant/commits/main)
[![Tests](https://img.shields.io/github/actions/workflow/status/Phil-0805/hoymiles-home-assistant/tests.yml?branch=main&label=tests%20%28main%29)](https://github.com/Phil-0805/hoymiles-home-assistant/actions/workflows/tests.yml)
[![HA tested](https://img.shields.io/badge/HA%20tested-2026.10.4%20%7C%202026.11.0-blue)](https://github.com/Phil-0805/hoymiles-home-assistant/actions/workflows/tests.yml)
[![Release downloads](https://img.shields.io/github/downloads/Phil-0805/hoymiles-home-assistant/total?label=release%20downloads)](https://github.com/Phil-0805/hoymiles-home-assistant/releases)
[![License MIT](https://img.shields.io/github/license/Phil-0805/hoymiles-home-assistant)](LICENSE)

[English](README.md) | **Deutsch**

Verbinde dein **S-Miles-Home-Konto** mit Home Assistant, um deine Solaranlage und
unterstützte Batterieeinstellungen über die Hoymiles-Cloud einzubinden.
Node-RED oder ein MQTT-Broker sind nicht erforderlich. Das Community-Projekt
ist unabhängig von Hoymiles und offiziell im HACS-Standardkatalog gelistet.

**v0.6.2** ergänzt den Sensor „Batterieheizung aktiv“, PV-Messwerte für
sechs HMT-Eingänge, optionale Historien-Abtastung und einen Prozentregler für
unterstützte HiFlow-800-Anlagen. Enduser-Anlagen profitieren von Verbesserungen
bei der Leistungsrichtung und bei Wartezeiten zwischen Live-Abrufen.

[Neu in v0.6.2](docs/release-0.6.2.md) · [Upgrade-Hinweise](#update-auf-062)

[Installation](#installation) · [Funktionen](#funktionen) · [Steuerung](#steuerung) ·
[Betatest](#beta-versionen-testen) · [Probleme](#probleme-untersuchen)

## Installation

1. HACS / Marketplace öffnen und nach **Hoymiles S-Miles Home** suchen.
   Die Integration ist im Standardkatalog; ein benutzerdefiniertes Repository
   muss nicht hinzugefügt werden.
2. Integration installieren und Home Assistant neu starten.
3. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen**
   **Hoymiles S-Miles Home** auswählen.
4. Den Kontotyp passend zur offiziellen App auswählen, E-Mail und Passwort
   eingeben und die Anlage auswählen. Für eine weitere Anlage die Integration
   erneut hinzufügen.

Falls die Anlagensuche nicht verfügbar ist, die numerische Station-ID manuell
eingeben. Siehe [Station-ID finden](#station-id-finden). Bei Updates müssen
vorhandene Integration und Entitäten nicht neu angelegt werden.

Ab v0.7.0b1 lassen sich Konto, Passwort und App-Profil einer bestehenden Anlage unter
**Einstellungen → Geräte & Dienste** im Menü des Integrationseintrags über
**Neu konfigurieren** ändern. Das neue Konto muss Zugriff auf dieselbe Anlage
haben. Home Assistant behält den Eintrag und seinen Verlauf. Welche Entitäten
verfügbar sind, hängt vom Kontoprofil und von den Gerätefunktionen ab.

## Kontoprofile

**S-Miles Home, S-Miles Installer und S-Miles Enduser sind unterschiedliche Apps.**
Das passende Profil auswählen; Anlagenbesitz allein bestimmt die API-Familie nicht.

| Profil | Umfang in v0.6.2 |
| --- | --- |
| Home | Die folgenden Funktionen und optionalen Steuerungen, soweit von der Anlage geliefert |
| Installer — experimentell, nur Lesen | Live-Stationswerte, Energiewerte und grundlegende Geräteidentität/Modell; keine Home-Steuerungen, Modulcharts oder zusätzlichen Wechselrichterwerte |
| Enduser — experimentell, nur Lesen | PV-/Speicher-Stationswerte und ausdrücklich gelieferte Standard-Ertragswerte; kein erforderlicher Gerätebaum, keine Gerätesteuerungen, Modulcharts oder zusätzlichen Wechselrichterwerte |

Installer-Kontozugriff und Enduser-Einrichtung wurden als funktionierend gemeldet.
Vollständige Messwertabdeckung ist nicht für jede Anlage bestätigt. Mehrere Werte
am gemeldeten HIS-6L-G3-Enduser-Aufbau können unverfügbar bleiben. Die letzten gemeldeten Aussetzer werden
noch untersucht. Siehe Umfang und
Grenzen für [Installer](docs/installer-app-protocol.md) und
[Enduser](docs/enduser-app-protocol.md).

## Funktionen

Die Verfügbarkeit hängt von Gerät, Firmware und Cloud-Antwort ab.

| Bereich | Funktionen |
| --- | --- |
| Aktuelle Daten | PV-, Netz-, Hausverbrauchs- und Batterieleistung; Verbindungsstatus und Batterieladezustand |
| Energie | Gelieferte Energiezähler der Anlage; lokal berechnete tägliche Lade-, Entlade- und Hausverbrauchsenergie |
| PV-Module | Leistung, Spannung und Strom aus Fünf-Minuten-Diagrammen; wählbare PV-Datenquelle |
| Batterie | Modus, Reserve-SOC und schreibgeschützte Statusdiagnose |
| Batteriesteuerung | Automatische Temperaturabfrage und getrennte Lade-/Entladeschlussstufen |
| Geräteeinstellungen | Heizaktivität und Freigabe automatischer Batterieheizung, LED-Farbe/-Helligkeit, Displayhelligkeit und getrennte Ausschaltverzögerungen |
| Ausgangsleistung | Watt-Regler bei vollständigen Cloud-Einstellungen, Prozentregler für unterstützte HiFlow-800-Anlagen und Nur-Lese-Anzeige für bestätigte Einzelwechselrichter ohne erkanntes Modell |
| Diagnose | Fehlerstelle und Fehlergrund bei Login-/Verbindungsproblemen sowie Wiederherstellungsversuch bei fehlender Live-Serveradresse |

Live-Abfragen folgen dem von Hoymiles vorgegebenen Intervall mit mindestens drei
Sekunden; Cloud-Stationssummen werden etwa einmal pro Minute angefragt.
Home-Moduldiagramme und Batterietemperaturen werden ungefähr alle fünf Minuten
aktualisiert. Chartwerte behalten ihre eigenen Messzeiten und sind keine
sekundenaktuellen Live-Werte. Einstellungen werden normalerweise alle 30 Minuten gelesen
und haben manuelle Aktualisierungsknöpfe. Vorübergehend fehlgeschlagene Leseabrufe
erhalten höchstens zwei zusätzliche Versuche nach einer und dann drei Minuten.
Anmeldefehler, Abruflimits und ungültige Einstellungen behalten ihre bisherige
Behandlung. Die Verfügbarkeit der Cloud kann sämtliche Messwerte beeinflussen.

## Steuerung

Unter **Einstellungen → Geräte & Dienste → Hoymiles S-Miles Home → Konfigurieren**:

| Option | Wirkung |
| --- | --- |
| **Steuerung freigeben (Batteriemodus, SOC und Ausgangsleistung)** | Batteriemodus, Reserve-SOC, getrennte Schlussstufen und unterstützte Ausgangsleistungseinstellungen |
| **Gerätesteuerung freigeben (Heizung, Licht und Display)** | Heizungsfreigabe, LED- und Displayeinstellungen |
| **Aufwecken und Ruhezustand der AC-Batterie erlauben (Beta)** | Zwei separate Buttons bei genau einem erkannten AC-Batteriecontroller; Home-Profil |
| **Zusätzliche Wechselrichter-Messwerte** | Optionale Wechselrichtertemperatur, Frequenz und AC-Spannung, soweit verfügbar |
| **Quelle der PV-Leistung** | Automatisch verwendet `pv2`, sofern geliefert, sonst `pv`. Eines der Cloud-Felder erst nach Vergleich mit der App fest auswählen. Null ist ein gültiger Messwert. Verfügbar für Home und Installer. |
| **Flussrichtung** | Nur Enduser. Die Vorgabe beibehalten, solange der Vergleich mit der App keine umgekehrten Batterie- oder Netzwerte zeigt. Bei Bedarf die passende Korrektur für die Anlage auswählen. |
| **Betriebsstatus des Speicherwechselrichters (experimentell)** | Nur Enduser, standardmäßig aus. Liest bei genau einem unterstützten Speicherwechselrichter höchstens einmal pro Minute den gemeldeten Betriebsmodus. Zum Vergleich die Wechselrichtertabelle in S-Miles Cloud öffnen. [Details und Grenzen](docs/login-and-eps-review-0.6.3.md#trying-the-beta-sensor) |
| **Zeitzone der Anlage** | Bestimmt die Tagesgrenze für Energiewerte und das Datum für Diagrammabrufe. Standard ist die Zeitzone von Home Assistant. Bei Abweichung die lokale Zeitzone der Anlage wählen. |
| **Historien-Abtastung** | Standardmäßig aus. Die optionalen Historiensensoren können Messwerte alle 10, 15, 30 oder 60 Sekunden veröffentlichen. Siehe die [Recorder-Anleitung](docs/history-sampling-usage.md#deutsch). |

Schreibzugriffe sind standardmäßig deaktiviert. Änderungen lesen zuerst die
aktuellen Einstellungen, erhalten zugehörige Werte und prüfen das Ergebnis durch
Rücklesen. Nach einer Änderung die App kontrollieren; gleichzeitige Änderungen
über App und HA vermeiden.

Die separat freizugebenden [Sleep-/Wake-Buttons](docs/battery-sleep-wake.md)
prüfen vor dem einmaligen Befehl den Controller frisch und
bestätigen den Cloud-Befehlsstatus. Ein dauerhafter Ruhezustand wird nicht gemessen.
Ruhezustand stoppt laut App Energieeingang und -ausgang und kann die Inselversorgung unterbrechen.

- **Reserve-SOC und Entladeschlussstufe sind getrennte Einstellungen.** Siehe
  [Details zu den Schlussstufen](docs/battery-charge-limit.md).
- **Heizungsfreigabe** erlaubt automatisches Heizen; sie erzwingt kein Heizen
  und zeigt keine Heizaktivität an. Der separate Sensor **Batterieheizung aktiv**
  zeigt den von der Anlage gemeldeten Heizstatus.
  Siehe [Geräteeinstellungen](docs/device-settings.md).
- **Ausgangsleistung** benötigt ausdrücklich gelieferte Cloud-Grenzen. Ein
  unverfügbarer Regler belegt keinen Gerätedefekt. Die separate zulässige
  Obergrenze und die Netzeinspeisegrenze werden dadurch nicht verändert.
  Siehe [Details zur Ausgangsleistung](docs/output-power-settings.md).

## Automationsbeispiel

Die [Beispielautomation](README.md#automation-example) erstellt eine
Home-Assistant-Benachrichtigung, wenn die gemessene PV-Leistung über 800 W
steigt und fünf Minuten darüber bleibt. Im YAML die Beispiel-Entitäts-ID durch
den eigenen Sensor **PV-Leistung** ersetzen und die Schwelle an die Anlage
anpassen.

Im Automationseditor stehen für freigegebene Steuerungen die üblichen
Home-Assistant-Aktionen zur Verfügung, etwa **Zahl: Wert setzen** oder
**Schaltfläche: Drücken**. Die verfügbaren Steuerungen und ihre Freigaben sind
oben beschrieben.

Mit dem experimentellen Enduser-Betriebsstatus kann eine Automation beim
Wechsel zu `off_grid` über den gemeldeten Inselbetrieb informieren. Für eine
Aussage über einen Netzausfall oder aktive Ersatzstromversorgung braucht es
weitere Signale.

## Gerätekompatibilität

Ab v0.7.0b1 prüft die Integration bei verfügbaren Live-Daten höchstens einmal
pro Stunde, ob neue Wechselrichter hinzugekommen sind. Das gilt für Installer
und für Home bei bestätigtem Gerätebaum, auch bei Hybridanlagen mit
unverändertem Speicher. Der erste Wechselrichter kann automatisch erscheinen,
wenn das vorhandene Gateway oder der Repeater weiterhin im Gerätebaum steht.
Ein Austausch oder Ausbau muss bei zwei planmäßigen Abrufen übereinstimmend
erkannt werden. Nach Änderungen am Speicher den Home-Eintrag neu laden.

| Aufbau | Bisherige Bestätigung |
| --- | --- |
| HMS-2000-4WB mit HiBattery | Aufbau des Maintainers; Modell-/PV-Anzeige und ausgewählte Batterie-/Gerätesteuerungen getestet |
| Standalone HMS-2000-4WB | Ein Tester bestätigt Tageswerte, nächtliche Nichtverfügbarkeit, erhaltene 2000-W-Einstellung und automatischen Wiederanlauf nach Sonnenaufgang |
| HMS-800-2WB | Modell- und PV-Anzeige bestätigt; Batterie-/Geräteeinstellungen können sich zwischen Anlagen unterscheiden |
| HiBattery 4020-X mit einem Zusatzspeicher | Nutzer bestätigt gewählte PV-Quelle, Temperaturen, Relaisrichtung und Batteriebefehle unter v0.5.1; [Issue #9](https://github.com/Phil-0805/hoymiles-home-assistant/issues/9) |

Diese Beobachtungen bestätigen nicht jede Einstellung oder Firmware. Der
Tests-Badge zeigt `main`; der HA-Badge nennt Versionen der aktuellen Testmatrix,
keine HA-Mindestversion. Modellnamen stammen aus eindeutigen Gerätedaten,
andernfalls bleibt die Anzeige allgemein. Fehlende Werte bleiben unverfügbar.
Batterie-Entitäten liefern nur mit unterstütztem Speicher sinnvolle Daten.
Berechnete Tagesenergien können bei Ausfällen Lücken enthalten und sind nicht
für Abrechnungszwecke geeignet.

## Update auf 0.6.2

**v0.6.2** installieren und Home Assistant Core neu starten. Bestehende
Konfigurationseinträge, Entitäten und Steuerungsfreigaben behalten. Betatester
können direkt auf Stable wechseln und Vorabversionen anschließend deaktivieren.

- Die separate Diagnose-Entität **Letzte Wechselrichtertemperatur** entfällt.
  Verweise in Dashboards/Automationen anpassen. Der normale Temperatursensor
  bleibt erhalten und wird ohne ausreichend frischen Messwert unverfügbar.
- Ursprüngliche Chart-Messzeiten bleiben erhalten. Fortschreitende verzögerte
  Daten können zwischen normalen Fünf-Minuten-Abrufen nutzbar bleiben;
  stehengebliebene oder alte Daten laufen weiterhin ab. Fehlende/veraltete
  Leistung wird nicht durch einen vermuteten nächtlichen Nullwert ersetzt.
- Eine bestätigte Leistungsgrenze kann bei nächtlichem Ausfall sichtbar bleiben.
  Das ist eine Einstellung im Arbeitsspeicher, kein Live-Messwert oder Beleg der
  physischen Ausgangsleistung. Nach Neustart muss sie erneut gelesen werden.
  Befehle brauchen weiterhin frische Werte, Grenzen, Freigaben und Rückbestätigung.
- Installer und Enduser bleiben innerhalb dieser Stable-Version experimentelle
  Leseprofile. Funktionierende Home-Einträge benötigen keinen Profilwechsel.

### Upgrade von Versionen vor 0.6.0

Hinweise der gewählten Veröffentlichung lesen, Update installieren und Home
Assistant neu starten. Bestehende Konfigurationseinträge und Entitäten behalten.

- Der Batteriemodus-Sensor verwendet Kennungen wie `self_consumption` und
  `time_of_use`, die übersetzt angezeigt werden. Templates mit Vergleichen auf
  den früheren englischen Sensortext anpassen. Befehlsauswahlwerte bleiben gleich.
- Der falsch zugeordnete Ladegrenzen-Regler aus b2 und sein Sensor entfallen.
  Betroffene Automationen bewusst auf die getrennten App-Schlussstufen umstellen.
- Batterietemperaturen benötigen die bisherige Freigabe nicht mehr.
  Zusätzliche Wechselrichterwerte bleiben optional.
- Der alte Sensor **Maximale Leistungseinstellung (Rohwert)** entfällt.
  Verweise in Dashboards oder Automationen anpassen; der Ausgangsleistungs-Regler bleibt.

## Beta-Versionen testen

Für den Alltag empfehlen wir Stable; freiwillige Betatester können weiterhin
Vorabversionen auswählen. Vorher die [Release-Hinweise](https://github.com/Phil-0805/hoymiles-home-assistant/releases)
der gewählten Version lesen und eine Sicherung erstellen.

- **Ab HA 2026.11 / Marketplace:** Unter **Einstellungen → Geräte & Dienste → Marketplace**
  die Geräteseite dieses Repositorys öffnen. Die standardmäßig deaktivierte
  Schalter-Entität **Pre-release** aktivieren und anschließend einschalten.
  Die angebotene Beta installieren oder auf der Repositoryseite über **Andere
  Version installieren** eine verfügbare Vorabversion auswählen.
- **Bis HA 2026.10 / HACS:** Dieses Repository öffnen, Vorabversionen aktivieren
  und über **Erneut herunterladen** die Beta auswählen. Die Beschriftung kann
  je nach HACS-Version abweichen.

Danach Home Assistant neu starten; vorhandene Integration und Entitäten behalten.
Messwerte anhand des [Gerätetestplans](docs/testing-0.5.0.de.md) mit der App
vergleichen. Bei Problemen Beta-/HA-Version, Gerätemodell und Beobachtung im
Issue nennen; keine Zugangsdaten, Tokens, Seriennummern oder privaten Screenshots
veröffentlichen. Tests von Batteriebefehlen sind freiwillig und benötigen die
Freigabe der Batteriesteuerung.

Zum Verlassen des Betakanals Vorabversionen deaktivieren. Für eine sofortige
Rückkehr die Sicherung von vor dem Betatest wiederherstellen; siehe die
[Marketplace-Hinweise zum Versionswechsel](https://www.home-assistant.io/integrations/marketplace/#installing-another-version).
Automationen werden bei geänderten Sensorzuständen nicht automatisch angepasst.

## Probleme untersuchen

Installierte Integrationsversion, HA-Version sowie Gerät und Firmware prüfen.
Bei Login-/Verbindungsfehlern unter **Einstellungen → System →
Protokolle → Home Assistant Core** nach `hoymiles_home.cloud_logging` suchen.
Diagnosemeldungen nennen `stage`, `reason` und gegebenenfalls numerische
Statuscodes. Details zu einzelnen Live-Abfragen im
Debug-Log. Siehe [Release- und Fehlerhinweise](docs/release-0.6.2.md).
Fehlende Live-Serveradresse und fehlgeschlagener Login können verschiedene
Ursachen haben. Bei ausbleibenden Messwerten mit der offiziellen App vergleichen.
Sind beide betroffen, kann eine gemeinsame Geräte-/Cloud-Störung vorliegen;
die konkrete Ursache ist damit noch nicht geklärt. Nach einem vorübergehenden
Startfehler kann das Nachladen der Einstellungen einige Minuten dauern.

Ab v0.7.0b1 erscheint unter **Einstellungen → System → Reparaturen** ein Hinweis,
wenn Hoymiles beim Start mit Installer oder Enduser ausdrücklich S-Miles Home
verlangt. Lässt sich die Anlage in S-Miles Home öffnen, wähle für den bestehenden
Eintrag über **Neu konfigurieren** den Kontotyp Home.

Installer und Enduser können außerdem einen Passwort- oder E-Mail-Schritt in
der offiziellen App verlangen. Schließe ihn dort ab und lade anschließend den
Integrationseintrag neu. Falls sich E-Mail-Adresse oder Passwort geändert
haben, speichere zuerst die neuen Zugangsdaten über **Neu konfigurieren**.

Bei Loginmeldungen die genaue App nennen: **S-Miles Home**, **S-Miles Installer**
oder **S-Miles Enduser**, außerdem das gewählte Kontoprofil. Ein Weblogin allein
bestätigt keinen Zugriff über die Home-API. Unvollständige Cloud-Felder können
auch ohne Anfragefehler einzelne Entitäten unverfügbar lassen. Dann die
betroffenen Entitätsnamen und eine datenschutzgeprüfte Diagnose mitgeben;
fehlende Messwerte und nicht unterstützte Funktionen werden nicht geraten.
Siehe [Änderung der Home-Anmeldung und Fehlerhinweise](docs/release-0.6.2b2.md).

Die Diagnose der betroffenen Integration unter **Geräte & Dienste** herunterladen.
Version, betroffene Einstellung und den passenden App-Vergleich in einem
[Issue](https://github.com/Phil-0805/hoymiles-home-assistant/issues) angeben.
Keine Zugangsdaten, Tokens, Seriennummern oder ungeschwärzten Screenshots
veröffentlichen.

## Manuelle Installation

Enthält die Veröffentlichung **hoymiles_home.zip**, dessen Inhalt direkt nach
`<config>/custom_components/hoymiles_home/` entpacken; dort muss unmittelbar
`manifest.json` liegen. Bei einem GitHub-Archiv **Source code (zip)** oder älteren
Releases den enthaltenen Ordner `custom_components/hoymiles_home` nach
`<config>/custom_components/` kopieren. Home Assistant neu starten und die
Integration unter **Geräte & Dienste** hinzufügen.

## Integration entfernen

Ab v0.7.0b1 kannst du einen ausgemusterten Wechselrichter auf seiner Home-Assistant-
Geräteseite löschen, nachdem du ihn aus der Hoymiles-Anlage entfernt hast und
die Geräteerkennung den Ausbau bestätigt hat. Home Assistant erlaubt das
Löschen, wenn das ausgewählte Gerät im geladenen und im frisch abgerufenen
Gerätebaum fehlt. Bei Home müssen beide denselben Speicher und einen weiteren
Wechselrichter bestätigen. Nach Ausbau des letzten Wechselrichters dient ein
eindeutig wiedererkanntes Gateway oder Speichergerät zur Bestätigung. Bei
Installer müssen beide Gerätebäume reine PV-Anlagen zeigen. Das Löschen
betrifft nur das Gerät und seine Entitäten in Home Assistant.

Unter **Einstellungen → Geräte & Dienste → Hoymiles S-Miles Home** den
Anlageneintrag über das Drei-Punkte-Menü löschen. Home Assistant entfernt die
zugehörigen Geräte und Entitäten. Vor der Deinstallation der Dateien alle
Anlageneinträge entfernen und Verweise in Dashboards, Automationen und der
Recorder-Konfiguration prüfen.

- Im **Marketplace** die Repository-Seite öffnen und **Deinstallieren** wählen. Falls
  angeboten, entfernt **Löschen und deinstallieren** die restlichen Anlageneinträge
  und die Dateien in einem Schritt. [Home-Assistant-Anleitung](https://www.home-assistant.io/integrations/marketplace/#uninstalling-a-repository)
- In **HACS** das Repository öffnen, den Download entfernen und Home Assistant neu starten.
- Bei **manueller Installation** `<config>/custom_components/hoymiles_home/` entfernen
  und Home Assistant neu starten.

In der Hoymiles-App ist keine Bereinigung nötig. Zuvor über Home Assistant
geänderte Geräteeinstellungen bleiben wirksam.

## Station-ID finden

Für die Einrichtung wird die numerische **Station-ID** (`sid`) der Anlage
benötigt. Die Seriennummer des Wechselrichters und die numerische `id`
eines einzelnen Geräts sind andere Kennungen.

1. [S-Miles Cloud](https://global.hoymiles.com) in einem Desktop-Browser öffnen
   und anmelden.
2. **Anlage** (**Plant** auf Englisch) öffnen und die eigene Anlage auswählen.
3. Auf der Detailseite die Adressleiste prüfen. Der Maintainer hat bestätigt,
   dass sich die Station-ID aus der URL der ausgewählten Anlage entnehmen lässt:
   `https://global.hoymiles.com/website/plant/detail/<station-id>`.
   Die numerische Station-ID in das Einrichtungsformular von Home Assistant kopieren.
4. Zur Orientierung: Oben links, direkt unter dem Anlagennamen, zeigt das
   Portal ebenfalls eine ID an. Beim Maintainer lautet die deutsche
   Beschriftung **Mikro-Energiespeicher ID**. Ein Nutzer in
   [Issue #2](https://github.com/Phil-0805/hoymiles-home-assistant/issues/2)
   nennt dagegen **PV microinverter ID**. Nicht pauschal davon ausgehen,
   dass jedes Feld mit einer dieser Beschriftungen die API-Station-ID enthält;
   den bestätigten Wert aus der URL verwenden.

Wer für diese Anlage bereits erfolgreich den Node-RED-Node `hoymiles-watch`
verwendet, kann dessen konfigurierten `sid` übernehmen. Node-RED ist nicht
erforderlich.

Bei Home/Installer wird der Gerätebaum-Zugriff für die eingegebene ID geprüft.
Enduser-Stationswerte verwenden stattdessen authentifizierte Metadaten für die
exakte Station und einen unterstützten Anlagentyp. Anschließend prüfen, ob Geräte
und Messwerte zur eigenen Anlage passen. Falls die URL anders aufgebaut ist
oder keine numerische Station-ID erkennbar ist, in Issue #2 nachfragen,
anstatt eine Seriennummer einzutragen. Niemals Passwörter, Login-Tokens oder
ungeschwärzte Diagnosedaten in einem öffentlichen Issue veröffentlichen.

## Datenschutz

Zugangsdaten werden per HTTPS an Hoymiles gesendet. Das Passwort liegt für die
erneute Anmeldung im lokalen HA-Konfigurationseintrag; System und Backups
entsprechend schützen. Kontotokens werden nur an HTTPS-Hosts von Hoymiles
übermittelt. Beim Login ist eine Weiterleitung auf denselben Auth-Pfad eines
ausdrücklich zugelassenen HTTPS-API-Hosts möglich, ohne den bisherigen Token
weiterzugeben. Andere API-Weiterleitungen bleiben gesperrt. Messwerte und Zugangsdaten gehen
weder an dieses Projekt noch an einen zusätzlichen Analysedienst. Neue
Cloud-Diagnoselogs enthalten feste Kennungen und Strukturangaben statt
Rohantworten, Gerätekennungen oder Zugangsdaten.

Die Cloud-API ist undokumentiert und kann sich ändern. Das Projekt ist nicht
unabhängig geprüft.

[MIT-Lizenz](LICENSE) · [Release-Hinweise](https://github.com/Phil-0805/hoymiles-home-assistant/releases) ·
[Gerätetestplan](docs/testing-0.5.0.de.md) · [Architektur und Entscheidungen (Englisch)](docs/architecture.md) · [Quality-Scale-Audit (Englisch)](docs/quality-scale.md)

## Optionale Historien-Abtastung

Optionale History-Abtastung für schnell wechselnde Sensoren wird in
[Issue #51](https://github.com/Phil-0805/hoymiles-home-assistant/issues/51) verfolgt.
Historiensensoren veröffentlichen Stichproben im gewählten Intervall.
Live-Sensoren aktualisieren sich weiterhin bei neuen Messwerten. Um weniger
Daten zu speichern, schließe die zugehörigen Live-Sensoren im Recorder aus
und verwende die Historiensensoren für Verlaufsgrafiken. Siehe die
[Recorder-Anleitung](docs/history-sampling-usage.md#deutsch).
