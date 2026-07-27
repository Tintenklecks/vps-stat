#!/usr/bin/env python3
"""Incrementally import NGINX access logs into an anonymised SQLite database."""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

LOG_RE = re.compile(
    r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^]]+)] "(?P<method>\S+) (?P<target>\S+) \S+" '
    r'(?P<status>\d{3}) (?P<bytes>\S+) "(?P<referer>[^"]*)" "(?P<agent>[^"]*)"'
)
HOST_LOG_RE = re.compile(r"^(?P<host>\S+) " + LOG_RE.pattern[1:])
BOT_RE = re.compile(r"bot|crawler|spider|slurp|bingpreview|facebookexternalhit", re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY, happened_at TEXT NOT NULL, day TEXT NOT NULL, hour TEXT NOT NULL,
  visitor_hash TEXT NOT NULL, host TEXT NOT NULL DEFAULT ', country TEXT NOT NULL, method TEXT NOT NULL, path TEXT NOT NULL,
  query TEXT NOT NULL, status INTEGER NOT NULL, response_bytes INTEGER NOT NULL,
  referer TEXT NOT NULL, referer_host TEXT NOT NULL, user_agent TEXT NOT NULL, is_bot INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_requests_time ON requests(happened_at);
CREATE INDEX IF NOT EXISTS idx_requests_path ON requests(path);
CREATE INDEX IF NOT EXISTS idx_requests_referrer ON requests(referer_host);
CREATE TABLE IF NOT EXISTS import_state (log_path TEXT PRIMARY KEY, offset INTEGER NOT NULL, inode INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS collector_state (id INTEGER PRIMARY KEY CHECK (id = 1), run_at TEXT NOT NULL);
"""

class GeoLocator:
    def __init__(self, database: str | None):
        self.reader = None
        if database:
            try:
                import geoip2.database  # optional dependency
                self.reader = geoip2.database.Reader(database)
            except (ImportError, OSError):
                print("Hinweis: GeoIP nicht verfügbar; Länder werden als 'Unknown' gespeichert.")

    def country(self, ip: str) -> str:
        if not self.reader:
            return "Unknown"
        try:
            return self.reader.country(ip).country.iso_code or "Unknown"
        except Exception:
            return "Unknown"

def anonymised_visitor(ip: str, salt: str) -> str:
    """Hashes an IP with a private salt; raw addresses are never stored."""
    try:
        address = ipaddress.ip_address(ip)
        network = ipaddress.ip_network(f"{address}/24" if address.version == 4 else f"{address}/56", strict=False)
        value = str(network.network_address)
    except ValueError:
        value = ip
    return hashlib.sha256(f"{salt}:{value}".encode()).hexdigest()[:24]

def setup(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    try:
        connection.execute("ALTER TABLE requests ADD COLUMN host TEXT NOT NULL DEFAULT '")
    except sqlite3.OperationalError:
        pass

def current_state(connection: sqlite3.Connection, path: Path) -> int:
    row = connection.execute("SELECT offset, inode FROM import_state WHERE log_path=?", (str(path),)).fetchone()
    stat = path.stat()
    return row[0] if row and row[1] == stat.st_ino and stat.st_size >= row[0] else 0

def parse(line: str):
    match = HOST_LOG_RE.match(line) or LOG_RE.match(line)
    if not match:
        return None
    data = match.groupdict()
    data.setdefault("host", "")
    try:
        happened_at = datetime.strptime(data["time"], "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
        target = urlsplit(data["target"])
        if not target.path:
            return None
        referer = data["referer"] if data["referer"] != "-" else ""
        return data, happened_at, target.path, target.query, referer, (urlsplit(referer).hostname or "").lower()
    except (ValueError, IndexError):
        return None

def import_log(connection: sqlite3.Connection, log: Path, salt: str, geo: GeoLocator) -> tuple[int, int]:
    offset = current_state(connection, log)
    added = skipped = 0
    with log.open("r", encoding="utf-8", errors="replace") as handle:
        handle.seek(offset)
        for line in handle:
            parsed = parse(line)
            if not parsed:
                skipped += 1
                continue
            data, at, path, query, referer, referer_host = parsed
            connection.execute(
                "INSERT INTO requests (happened_at,day,hour,visitor_hash,host,country,method,path,query,status,response_bytes,referer,referer_host,user_agent,is_bot) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (at.isoformat(), at.date().isoformat(), at.strftime("%Y-%m-%d %H:00"), anonymised_visitor(data["ip"], salt), data["host"].lower(), geo.country(data["ip"]), data["method"], path, query, int(data["status"]), 0 if data["bytes"] == "-" else int(data["bytes"]), referer, referer_host, data["agent"], int(bool(BOT_RE.search(data["agent"]))))
            )
            added += 1
        final_offset = handle.tell()
    stat = log.stat()
    connection.execute("INSERT INTO import_state(log_path,offset,inode) VALUES(?,?,?) ON CONFLICT(log_path) DO UPDATE SET offset=excluded.offset,inode=excluded.inode", (str(log), final_offset, stat.st_ino))
    connection.execute("INSERT INTO collector_state(id,run_at) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET run_at=excluded.run_at", (datetime.now(timezone.utc).isoformat(),))
    connection.commit()
    return added, skipped

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True, type=Path, help="NGINX access log (combined format)")
    parser.add_argument("--database", default="analytics.sqlite3", type=Path)
    parser.add_argument("--salt-file", default=".visitor-salt", type=Path)
    parser.add_argument("--geoip-database", help="Optional GeoLite2-Country.mmdb path")
    args = parser.parse_args()
    if not args.salt_file.exists():
        args.salt_file.write_text(hashlib.sha256(str(datetime.now()).encode()).hexdigest(), encoding="ascii")
        args.salt_file.chmod(0o600)
    salt = args.salt_file.read_text(encoding="ascii").strip()
    with sqlite3.connect(args.database) as connection:
        setup(connection)
        added, skipped = import_log(connection, args.log, salt, GeoLocator(args.geoip_database))
    print(json.dumps({"imported": added, "skipped": skipped, "database": str(args.database)}))

if __name__ == "__main__":
    main()
