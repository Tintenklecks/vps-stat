# NGINX Analytics Dashboard

Zwei Python-Skripte importieren NGINX-Access-Logs inkrementell in SQLite und stellen ein kompaktes Dashboard bereit. Es werden keine Roh-IP-Adressen gespeichert: Besucher werden mit einem lokalen Salt aus anonymisierten Netzpräfixen gehasht.

## Start

```bash
python3 collector.py --log /var/log/nginx/access.log --database analytics.sqlite3
python3 dashboard.py --database analytics.sqlite3
```

Das Dashboard ist dann unter `http://127.0.0.1:7040` erreichbar. Es sollte hinter NGINX mit Authentifizierung veröffentlicht werden, nicht direkt im Internet.

Der Collector erwartet das NGINX-Standardformat `combined`. Für Länder optional GeoLite2-Country installieren (`pip install geoip2`) und ausführen:

```bash
python3 collector.py --log /var/log/nginx/access.log --geoip-database /pfad/GeoLite2-Country.mmdb
```

## Cron

Beispiel für einen Lauf alle 15 Minuten (Zeitplan später anpassen):

```cron
*/15 * * * * /usr/bin/python3 /pfad/collector.py --log /var/log/nginx/access.log --database /pfad/analytics.sqlite3 >> /var/log/nginx-analytics.log 2>&1
```

Bei Logrotation erkennt der Collector die neue Datei und beginnt dort bei Offset 0. Komprimierte, bereits rotierte Logs können einmalig in eine separate Datei entpackt und mit eigenem Pfad importiert werden.

## Enthaltene Kennzahlen

Anfragen, geschätzte Besucher, erfolgreiche Seitenaufrufe, Fehler, Zeitverlauf, beliebteste URLs, Länder (optional GeoIP) und externe Referrer. Suchbegriffe werden von Suchmaschinen normalerweise nicht mehr im Referer übermittelt; dafür wäre später eine Google-Search-Console-Integration der passende Ausbau.
