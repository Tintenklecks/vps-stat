# Eigener Browser-Tracker

Der Tracker wird vom Analytics-Dienst ausgeliefert und sendet seine Daten als First-Party-Request an die jeweils besuchte Website. Er verwendet ohne Einwilligung keinen persistenten Identifier. Erst wenn die Website `window.analyticsConsent(true)` aufruft, erzeugt er eine zufällige Besucher- und Sitzungs-ID im Browser.

## NGINX je Website

In jeden `server`-Block der zu messenden Domain einfügen:

```nginx
location = /analytics/event {
    proxy_pass http://127.0.0.1:7020/analytics/event;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
```

Danach das Skript auf den zu messenden Seiten einbinden:

```html
<script defer src="https://analytics.aiia.li/tracker.js" data-endpoint="/analytics/event"></script>
```

Das Script erfasst Seitenaufrufe, Aufenthaltsdauer, externe Linkklicks und einfache Ladezeiten. Es übermittelt keine Formulardaten. Die zufällige Kennung wird erst nach Zustimmung erzeugt. Die vorhandene Consent-Lösung der Seite muss dazu nach einer Zustimmung ausführen:

```js
window.analyticsConsent(true);
```

Beim Widerruf:

```js
window.analyticsConsent(false);
```
