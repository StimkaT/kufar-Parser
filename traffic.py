"""Kufar HTTP telemetry. Keep anonymous aggregates only; never store URLs."""
import asyncio
from contextvars import ContextVar

# Identify the filter waiting for a shared API gate, including time in its queue.
filter_state = ContextVar("filter_state", default=None)
checking = ContextVar("checking", default=False)
import logging
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from email.utils import parsedate_to_datetime
from threading import Lock

import locations

LINE = re.compile(rb'^(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d,\d+ INFO HTTP Request: [A-Z]+ https://([\w.-]+\.)?kufar\.by/([^ ?"]*)[^ ]* "HTTP/[^ ]+ (\d{3})')
scan_lock = Lock()


def connect():
    folder = locations.roots.get("traffic", locations.BASE / "data")
    folder.mkdir(exist_ok=True)
    return sqlite3.connect(folder/"traffic.sqlite3", timeout=10)


def ingest():
    with scan_lock, closing(connect()) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS totals(minute INTEGER, kind TEXT, code INTEGER, n INTEGER,
            PRIMARY KEY(minute,kind,code));
        CREATE TABLE IF NOT EXISTS cursor_log(id INTEGER PRIMARY KEY, pos INTEGER);
        CREATE TABLE IF NOT EXISTS pace(kind TEXT PRIMARY KEY, delay REAL, resume REAL);
        """)
        path = locations.log()
        if not path.is_file():
            return
        counts = Counter()
        cursor = db.execute("SELECT pos FROM cursor_log WHERE id=1").fetchone()
        with path.open("rb") as stream:
            size = stream.seek(0,2)
            stream.seek(cursor[0] if cursor and cursor[0]<=size else 0)
            pos = stream.tell()
            previous = None
            while pos < size:
                line = stream.readline()
                if not line.endswith(b"\n"):
                    break
                pos = stream.tell()
                match = LINE.match(line)
                if not match:
                    continue
                stamp,host,route,code = match.groups()
                if stamp != previous:
                    minute = int(datetime.strptime(stamp.decode(),"%Y-%m-%d %H:%M").timestamp())//60
                    previous = stamp
                if route.startswith(b"item/"):
                    kind = "items"
                elif route.startswith(b"ads-search/"):
                    kind = "search"
                elif (host or b"").startswith(b"rms"):
                    kind = "photos"
                else:
                    kind = "other"
                counts[minute,kind,int(code)] += 1
        db.executemany("""INSERT INTO totals VALUES(?,?,?,?)
            ON CONFLICT(minute,kind,code) DO UPDATE SET n=n+excluded.n""",
            ((*k,n) for k,n in counts.items()))
        db.execute("INSERT OR REPLACE INTO cursor_log VALUES(1,?)",(pos,))


def report(period="all"):
    ingest()
    now = int(time.time())//60
    with scan_lock, closing(connect()) as db:
        first,total = db.execute("SELECT min(minute),sum(n) FROM totals").fetchone()
        start = {"hour":now-59,"day":now-1439,"week":now-10079}.get(period,first or now)
        step = max(1,(now-start+120)//120)
        bins = [[0,0,0] for _ in range(max(1,(now-start)//step+1))]
        kinds = Counter()
        limited_by_kind = Counter()
        hour = [0,0,0]
        current = 0
        rows = db.execute("""SELECT minute,kind,sum(n),sum(n*(code BETWEEN 200 AND 299)),
            sum(n*(code=429)) FROM totals WHERE minute BETWEEN ? AND ? GROUP BY minute,kind""",
            (min(start,now-59),now))
        for minute,kind,*values in rows:
            if minute >= now-59:
                hour = [a+b for a,b in zip(hour,values)]
                if minute == now:
                    current += values[0]
            if minute >= start:
                i = (minute-start)//step
                bins[i] = [a+b for a,b in zip(bins[i],values)]
                kinds[kind] += values[0]
                limited_by_kind[kind] += values[2]
    return dict(first=first,total=total or 0,start=start,step=step,bins=bins,kinds=kinds,hour=hour,current=current,
                limited_by_kind=limited_by_kind)


def retry_seconds(value, now):
    try:
        if value and value.strip().isdigit():
            return max(0,int(value))
        if value:
            return max(0,parsedate_to_datetime(value).timestamp()-now)
    except (ValueError,TypeError,OverflowError,OSError):
        pass
    return 0


class Pace:
    def __init__(self,kind,initial,floor):
        self.kind,self.delay,self.floor = kind,initial,floor
        self.resume = self.next = self.good = 0
        self.lock = asyncio.Lock()
        self.discovery = asyncio.Lock()
        self.cache = {}

    def restore(self):
        with scan_lock, closing(connect()) as db:
            row = db.execute("SELECT delay,resume FROM pace WHERE kind=?",(self.kind,)).fetchone()
            if row:
                self.delay,self.resume = row

    def persist(self):
        with scan_lock, closing(connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO pace VALUES(?,?,?)",(self.kind,self.delay,self.resume))

    def feedback(self,code,header,now):
        if code in (403,429):
            self.delay = min(300,self.delay*1.6)
            self.resume = now+max(60,2*self.delay,retry_seconds(header,now))
            self.good = 0
            return True
        if 200<=code<300:
            self.good += 1
            if self.good>=40 and self.delay>self.floor:
                self.delay = max(self.floor,self.delay*.9)
                self.good = 0
                return True
        return False

    async def get(self,client,url,**kwargs):
        # Only one discovery request may queue on the common FIFO at a time.
        if self.kind == "items" and not checking.get():
            async with self.discovery:
                return await self._send(client,url,**kwargs)
        return await self._send(client,url,**kwargs)

    async def _send(self,client,url,**kwargs):
        async with self.lock:
            now = time.time()
            if self.kind=="items":
                cached = self.cache.get(url)
                if cached and cached[0]>now:
                    return cached[1]
            await asyncio.sleep(max(0,self.resume-now,self.next-now))
            started = time.time()
            self.next = started+self.delay
            response = await client.get(url,**kwargs)
            now = time.time()
            if self.feedback(response.status_code,response.headers.get("Retry-After"),now):
                await asyncio.to_thread(self.persist)
            if self.kind=="items" and response.status_code==200:
                self.cache = {k:v for k,v in self.cache.items() if v[0]>now}
                if len(self.cache)>=16:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[url] = (now+45,response)
            return response


gates = {}
queue = dict(count=0,waiting=0,interval=5,cycle=0)


async def start():
    await asyncio.to_thread(ingest)
    gates.update(items=Pace("items",5,1),search=Pace("search",.4,.25))
    for gate in gates.values():
        await asyncio.to_thread(gate.restore)


async def get(kind,client,url,**kwargs):
    if kind not in gates:
        return await client.get(url,**kwargs)
    state = filter_state.get()
    if state is None:
        return await gates[kind].get(client,url,**kwargs)
    state["waiting_api"] = kind
    try:
        return await gates[kind].get(client,url,**kwargs)
    finally:
        state.pop("waiting_api", None)


async def stats(period="all"):
    result = await asyncio.to_thread(report,period)
    live = queue.copy()
    for name,gate in gates.items():
        live[name] = dict(delay=round(gate.delay,2),pause=max(0,round(gate.resume-time.time())))
    import bulk_check
    if bulk_check.enabled:
        live["sweep"] = await bulk_check.report()
    return dict(result,live=live)
