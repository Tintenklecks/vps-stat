#!/usr/bin/env python3
"""Serve the NGINX analytics dashboard from its SQLite database."""
from __future__ import annotations

import argparse
import html
import os
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

EVENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS browser_events (
 id INTEGER PRIMARY KEY, happened_at TEXT NOT NULL, host TEXT NOT NULL, path TEXT NOT NULL, query TEXT NOT NULL,
 referrer_host TEXT NOT NULL, event_type TEXT NOT NULL, client_id TEXT, session_id TEXT, consented INTEGER NOT NULL, metadata TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_browser_events_time ON browser_events(happened_at);
CREATE INDEX IF NOT EXISTS idx_browser_events_page ON browser_events(host,path);
"""

def setup_tracking(database: Path):
    with sqlite3.connect(database) as db: db.executescript(EVENT_SCHEMA)

PAGE = """<!doctype html><html lang='de'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Web-Analytics</title><script src='https://cdn.jsdelivr.net/npm/chart.js'></script><style>body{font:15px system-ui;margin:0;background:#f5f7fb;color:#172033}header,main{max-width:1200px;margin:auto;padding:20px}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.card,section{background:white;border-radius:10px;padding:16px;box-shadow:0 1px 3px #0001}.number{font-size:28px;font-weight:700}section{margin-top:16px}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px;border-bottom:1px solid #edf0f5}a{color:#1769d1;text-decoration:none}@media(max-width:700px){.cards{grid-template-columns:repeat(2,1fr)}}</style></head><body><header><h1>Web-Analytics</h1><label>Zeitraum <select id='days'><option value='1'>Letzte 24 Stunden</option><option value='7' selected>Letzte 7 Tage</option><option value='30'>Letzte 30 Tage</option><option value='90'>Letzte 90 Tage</option></select></label><p id='last-run'>Letzter Import: wird geladen …</p></header><main><div class='cards' id='cards'></div><section><h2>Anfragen im Zeitverlauf</h2><canvas id='trend'></canvas></section><section><h2>Meistbesuchte Seiten</h2><table id='pages'></table></section><section><h2>Herkunftsländer</h2><table id='countries'></table></section><section><h2>Externe Referrer</h2><table id='referrers'></table></section></main><script>let chart;const esc=s=>String(s).replace(/[&<>\"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]));const table=(id,heads,rows,link)=>document.querySelector(id).innerHTML='<tr>'+heads.map(x=>'<th>'+x+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+r.map((x,i)=>'<td>'+(link&&i===0?'<a href="'+esc(x)+'" target="_blank">'+esc(x)+'</a>':esc(x))+'</td>').join('')+'</tr>').join('');async function load(){let d=await fetch('/api/summary?days='+days.value).then(r=>r.json());document.getElementById('last-run').textContent='Letzter Import: '+(d.last_import ? new Date(d.last_import).toLocaleString('de-DE') : 'Noch kein Import');cards.innerHTML=[['Anfragen',d.total_requests],['Besucher',d.visitors],['Seitenaufrufe',d.pageviews],['Fehler (4xx/5xx)',d.errors]].map(x=>'<div class=card><div>'+x[0]+'</div><div class=number>'+x[1]+'</div></div>').join('');if(chart)chart.destroy();chart=new Chart(trend,{type:'line',data:{labels:d.trend.map(x=>x[0]),datasets:[{label:'Anfragen',data:d.trend.map(x=>x[1]),borderColor:'#1769d1',tension:.25}]}});table('#pages',['Seite','Aufrufe','Besucher'],d.pages,true);table('#countries',['Land','Aufrufe','Besucher'],d.countries);table('#referrers',['Domain','Aufrufe'],d.referrers)}days.onchange=load;load();</script></body></html>"""

def rows(db, query, params=()): return [list(row) for row in db.execute(query, params)]
def summary(database: Path, days: int):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with sqlite3.connect(database) as db:
        q = "WHERE happened_at >= ? AND is_bot=0"
        one = lambda field: db.execute(f"SELECT {field} FROM requests {q}", (since,)).fetchone()[0]
        return {"total_requests":one("count(*)"),"visitors":one("count(DISTINCT visitor_hash)"),"pageviews":one("count(*) FILTER (WHERE method='GET' AND status < 400)"),"errors":one("count(*) FILTER (WHERE status >= 400)"),"last_import":(db.execute("SELECT run_at FROM collector_state WHERE id=1").fetchone() or [None])[0],"trend":rows(db,f"SELECT day,count(*) FROM requests {q} GROUP BY day ORDER BY day",(since,)),"pages":rows(db,f"SELECT path,count(*),count(DISTINCT visitor_hash) FROM requests {q} AND status < 400 GROUP BY path ORDER BY count(*) DESC LIMIT 15",(since,)),"countries":rows(db,f"SELECT country,count(*),count(DISTINCT visitor_hash) FROM requests {q} GROUP BY country ORDER BY count(*) DESC LIMIT 15",(since,)),"referrers":rows(db,f"SELECT referer_host,count(*) FROM requests {q} AND referer_host != '' GROUP BY referer_host ORDER BY count(*) DESC LIMIT 15",(since,))}

def handler(database: Path):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if urlparse(self.path).path != "/analytics/event": self.send_error(404); return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 16384: raise ValueError
                payload = json.loads(self.rfile.read(length))
                event_type = payload.get("type")
                if event_type not in {"pageview", "engagement", "external_click", "web_vitals"}: raise ValueError
                page = urlparse(payload.get("path", "/"))
                referer_host = urlparse(payload.get("referrer", "")).hostname or ""
                host = self.headers.get("Host", "").split(":")[0].lower()
                client_id = payload.get("client_id") if isinstance(payload.get("client_id"), str) and len(payload.get("client_id")) <= 64 else None
                session_id = payload.get("session_id") if isinstance(payload.get("session_id"), str) and len(payload.get("session_id")) <= 64 else None
                metadata = {key: payload[key] for key in ("language", "timezone", "screen", "seconds", "target_host", "load_ms", "dom_ms") if key in payload}
                with sqlite3.connect(database) as db: db.execute("INSERT INTO browser_events(happened_at,host,path,query,referrer_host,event_type,client_id,session_id,consented,metadata) VALUES(?,?,?,?,?,?,?,?,?,?)", (datetime.now(timezone.utc).isoformat(), host, page.path or "/", str(payload.get("query", ""))[:2048], referer_host, event_type, client_id, session_id, int(payload.get("consent") is True), json.dumps(metadata)))
                self.send_response(204); self.end_headers()
            except (ValueError, TypeError, json.JSONDecodeError): self.send_error(400)
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/tracker.js":
                body, content_type = Path(__file__).with_name("tracker.js").read_bytes(), "application/javascript; charset=utf-8"
            elif parsed.path == "/":
                body, content_type = PAGE.encode(), "text/html; charset=utf-8"
            elif parsed.path == "/api/summary":
                try: days = max(1, min(365, int(parse_qs(parsed.query).get("days", [7])[0])))
                except ValueError: days = 7
                try: body = json.dumps(summary(database, days)).encode(); content_type = "application/json"
                except sqlite3.OperationalError: self.send_error(503, "Noch keine Datenbank vorhanden. Erst collector.py ausführen."); return
            else: self.send_error(404); return
            self.send_response(200); self.send_header("Content-Type", content_type); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *_): pass
    return Handler

def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument("--database",default="analytics.sqlite3",type=Path); parser.add_argument("--host",default="127.0.0.1"); parser.add_argument("--port",default=7040,type=int); args=parser.parse_args()
    setup_tracking(args.database)
    server=ThreadingHTTPServer((args.host,args.port),handler(args.database)); print(f"Dashboard: http://{args.host}:{args.port}"); server.serve_forever()
if __name__ == "__main__": main()
