"""Shared automatic valuation scope. Keep historical ML results outside the queue."""
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
import time

WINDOW = 72 * 3600
WITHDRAWN = {'sold', 'removed', 'expired', 'absent'}
CLOSED = {'Куплено', 'Подготовка', 'На продаже', 'Продано', 'Упущено'}


def deadline(status, disappeared, now):
    if status not in WITHDRAWN:
        return 0
    if isinstance(disappeared, (float, int)) and math.isfinite(disappeared):
        if 0 < disappeared <= now < disappeared + WINDOW:
            return disappeared + WINDOW
    return None


def select(cards, records, blocked, now):
    memberships, limits = {}, {}
    for uid, row in cards.items():
        candidate = row.pop('_ai_candidate', None)
        if not candidate or uid in blocked or row.get('archived'):
            continue
        if records.get(uid, {}).get('stage') in CLOSED:
            continue
        sources, status, disappeared = candidate
        end = deadline(status, disappeared, now)
        if sources and end is not None:
            memberships[uid] = sources
            limits[uid] = end
    return memberships, limits


def sync(db, limits, memberships=None):
    db.execute("CREATE TABLE IF NOT EXISTS ai_scope(uid TEXT PRIMARY KEY, deadline REAL NOT NULL, profiles TEXT NOT NULL)")
    previous = {u:(t,p) for u,t,p in db.execute("SELECT uid,deadline,profiles FROM ai_scope")}
    db.executemany("DELETE FROM ai_scope WHERE uid=?", ((u,) for u in previous.keys()-limits.keys()))
    rows = ((u,t,json.dumps(sorted(memberships[u])) if memberships else '') for u,t in limits.items())
    db.executemany("INSERT OR REPLACE INTO ai_scope VALUES(?,?,?)",
                   ((u,t,p) for u,t,p in rows if previous.get(u) != (t,p)))


def present(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name='ai_scope'").fetchone() is not None


def clause(db, alias='i'):
    # Standalone training databases have no Radar inventory.
    if not present(db):
        return '1'
    return f"{alias}.uid IN (SELECT uid FROM ai_scope WHERE deadline=0 OR deadline>unixepoch('now','subsec'))"


def allowed(db, uid):
    if not present(db):
        return True
    row = db.execute('SELECT profiles FROM ai_scope WHERE uid=? AND (deadline=0 OR deadline>?)',
                     (uid, time.time())).fetchone()
    if not row or not row[0]:
        return bool(row)
    stage = db.execute("SELECT json_extract(body,'$.stage') FROM journal WHERE uid=?", (uid,)).fetchone()
    if stage and stage[0] in CLOSED:
        return False
    root = Path(db.execute('PRAGMA database_list').fetchone()[2]).parent
    return current(root, uid, json.loads(row[0]))


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2))


def current(root, uid, profiles):
    # Recheck mutable exclusions between inventory snapshots.
    try:
        if (root/'favorites.sqlite3').exists():
            with readonly(root/'favorites.sqlite3') as db:
                if db.execute('SELECT 1 FROM negative WHERE ad_id=? AND active=1', (uid,)).fetchone():
                    return False
        with readonly(root/'market.sqlite3') as db:
            rows = db.execute("""SELECT m.profile,w.summary FROM favorites f
                JOIN membership m ON f.id=m.fid LEFT JOIN watches w ON f.id=w.fid
                LEFT JOIN recycling r ON r.fid=m.fid AND r.profile=m.profile
                WHERE f.ad_id=? AND m.disposition=0 AND r.expires IS NULL""", (uid,))
            for profile, raw in rows:
                if profile in profiles:
                    summary = json.loads(raw or '{}')
                    return deadline(summary.get('known'), summary.get('disappeared'), time.time()) is not None
    except (sqlite3.Error, ValueError):
        return False
    return False


def ready(path, uid):
    with readonly(path) as db:
        return allowed(db, uid)
