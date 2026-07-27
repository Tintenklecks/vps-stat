# Arbeitsanweisung — SEO-Server-Statistik-Dashboard produktiv machen

Ziel: Das bestehende Design (`SEO Dashboard.dc.html`) bleibt unverändert als UI-Referenz. Gebaut wird das Backend plus eine Datenschicht, die genau die Felder liefert, die das Dashboard heute mit Mock-Daten füllt.

## 1. Datenquellen

**A) NGINX Access-Log** (Zeile → Event `request`)
Felder: `ts`, `site_host`, `method`, `path`, `query`, `status`, `bytes`, `referrer_url`, `referrer_host`, `user_agent`, `is_bot`, `visitor_hash`, `country` (aktuell konstant `Unknown`), `request_time`/`upstream_time` falls im Logformat vorhanden.

Wichtig:
- `visitor_hash` = gesalzener Hash des IP-Netzes (IPv4 /24, IPv6 /56). Rohe IP wird nicht persistiert — auch nicht temporär in Logs der Pipeline.
- `site_host` muss aus `$host` geloggt werden. Ohne dieses Feld funktioniert die Domain-Auswahl nicht. Wenn es im aktuellen Logformat fehlt: Logformat erweitern, bevor irgendetwas anderes gebaut wird.
- Empfohlenes Logformat ergänzen um: `$host`, `$request_time`, `$upstream_response_time`, `$http_referer`, `$http_user_agent`, `$body_bytes_sent`.

**B) tracker.js** (Browser → Event `pageview`, `time_on_page`, `nav_timing`, `outbound_click`, `consent_granted`)
Immer: `path`, `utm_source|medium|campaign|term|content`, `referrer_host`, `event_type`, `site_host`, Timing-Werte.
Nur nach Consent: `client_id`, `session_id`, `language`, `timezone`, `screen`.

Regel: Consent-gated Felder werden serverseitig verworfen, wenn kein Consent-Flag mitkommt — nicht gespeichert und später gefiltert.

## 2. Speicherung

Zwei Tabellen, Zeitreihen-taugliche DB (ClickHouse, TimescaleDB oder Postgres mit BRIN-Index auf `ts`):

```
requests(ts, site_host, method, path, query, status, bytes, referrer_host,
         user_agent, bot_name, is_bot, visitor_hash, ttfb_ms, country)
events(ts, site_host, event_type, path, referrer_host,
       utm_source, utm_medium, utm_campaign, utm_term, utm_content,
       tos_seconds, dom_interactive_ms, dom_content_loaded_ms, load_ms,
       outbound_host, consent bool, client_id, session_id, language, timezone, screen_w, screen_h)
```

Indizes/Sortierung: `(site_host, ts)` primär, zusätzlich `(site_host, path, ts)` und `(site_host, status, ts)`.

Aufbewahrung: Rohzeilen 90 Tage, danach vorberechnete Stunden-Aggregate unbegrenzt. Das Dashboard braucht 90d als längstes Fenster — Aggregate reichen für 30d/90d, Rohdaten nur für 24h/7d und den Raw-Log-Tab.

## 3. Bot-Klassifizierung

- Klassifizierung ausschließlich über User-Agent, Ergebnis in `bot_name` (Googlebot, GPTBot, bingbot, ClaudeBot, PerplexityBot, AhrefsBot, SemrushBot, Applebot, YandexBot, facebookexternalhit, `unclassified`).
- Kein Reverse-DNS-Verify in v1. Das UI sagt das explizit — diese Aussage muss wahr bleiben.
- Musterliste als Config-Datei, nicht im Code hartverdrahtet.

## 4. Sessionisierung

- Human-Session = gleicher `visitor_hash` + gleicher `site_host`, Lücke > 30 Minuten beendet die Session. Bots werden nie sessionisiert.
- Tracker-Sessions (`session_id`) nur für den Tracker-Tab verwenden, nicht mit Log-Sessions vermischen. Die beiden Zahlen dürfen abweichen; das ist erwartet.

## 5. API

Ein Endpoint pro Tab, alle mit denselben Query-Parametern:

```
GET /api/{overview|pages|crawl|errors|acquisition|performance|tracker|log}
  ?range=24h|7d|30d|90d
  &site=all|<site_host>
  &bot=<bot_name>        (optional, Crawl-Tab-Filter)
  &status=<code>         (optional, Fehler-Tab-Filter)
  &sort=<spalte>         (optional, Tabellen)
```

Antwortformat: genau die Objektstruktur, die `renderVals()` im Design heute erzeugt. Diese Funktion ist die Spezifikation — jedes Feld dort (`kpis`, `chart`, `statusRows`, `heat`, `coverage`, `domainRows`, `pageRows`, `orphans`, `paramRows`, `botRows`, `crawlRows`, `wasteCards`, `errorRows`, `errChart`, `redirects`, `referrers`, `campaigns`, `searchRefs`, `outbound`, `channels`, `perfRows`, `slowPaths`, `sizeRows`, `bandwidth`, `events`, `tosBuckets`, `dimBlocks`, `logRows`) muss mit identischem Namen und Typ geliefert werden. Formatierung (k/M, Prozent, ms) bleibt im Frontend.

Jede Antwort enthält zusätzlich `comparison`: dieselben KPI-Werte für die Vorperiode, damit die Deltas echt gerechnet und nicht geschätzt werden.

## 6. Ableitungen, die definiert werden müssen

- **Crawl-Waste**: Bot-Hit gilt als verschwendet, wenn eine der Bedingungen zutrifft — Status 3xx/4xx/5xx, Query-String vorhanden und Pfad ohne Query existiert bereits, Pfad matcht eine konfigurierte Low-Value-Regel (`/search`, `/blog/tag/*`, Paginierung ab Seite 3). Regeln als Config, pro Domain überschreibbar.
- **Query-String-Noise**: Gruppierung nach Parametername, gezählt werden distinct URLs pro kanonischem Pfad.
- **Orphan/Thin**: Pfad mit Bot-Hits > 0, Human-Hits unter Schwellwert (Default 5 im Fenster) und keinem einzigen internen oder externen Referrer.
- **Entry/Exit-Rate**: aus der Log-Session — erste bzw. letzte Anfrage der Session.
- **p75 TTFB**: aus `request_time`; falls nicht geloggt, Panel leer lassen mit Hinweis statt Schätzwert.

## 7. Nicht verhandelbar

- Keine rohen IPs, keine cross-site-Identifier, kein Zusammenführen von `client_id` über `site_host` hinweg.
- `country` bleibt `Unknown`, solange keine GeoIP-Datenbank konfiguriert ist. Das Feld im UI nicht ausblenden — der Coverage-Block sagt, warum es fehlt, und das ist die gewünschte Aussage.
- Fehlende Daten werden als fehlend dargestellt, nie interpoliert.

## 8. Reihenfolge der Umsetzung

1. Logformat um `$host` und Timings erweitern, Parser + Ingest, Tabellen.
2. Bot-Klassifizierung und Sessionisierung.
3. `/api/overview` inklusive `domainRows` — damit ist der Domain-Umschalter live.
4. Restliche Endpoints in der Tab-Reihenfolge.
5. Tracker-Ingest mit Consent-Gate.
6. Stunden-Aggregate und Retention-Job.

## 9. Abnahmekriterien

- Domain-Umschalter und Zeitraum-Umschalter greifen auf alle acht Tabs durch; kein Panel zeigt Werte einer anderen Domain.
- Deltas stammen aus echten Vorperioden-Werten.
- Consent-gated Felder sind für nicht-consentete Sessions in der Datenbank nicht vorhanden (Stichprobe prüfen, nicht nur die API-Antwort).
- Alle Zahlen im UI lassen sich per SQL-Query auf den Rohdaten reproduzieren.

