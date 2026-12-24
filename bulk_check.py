"""Reconcile fresh search responses against monitored lots without fetching cards."""
import json
import logging
import math
import time
import asyncio
import sqlite3

import favorites
import lot_tracking as tracking

enabled = False
measuring_since = 0
SCHEMA = """
CREATE TABLE IF NOT EXISTS sweep(start REAL PRIMARY KEY, completed REAL);
CREATE TABLE IF NOT EXISTS sweep_pages(
    scope TEXT PRIMARY KEY, start REAL NOT NULL, cursor TEXT, visited TEXT NOT NULL,
    finished INTEGER NOT NULL, attempts INTEGER NOT NULL, ready REAL NOT NULL, touched REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sweep_lot(
 start REAL, uid TEXT, bulk REAL, direct REAL, errors INTEGER DEFAULT 0,
 PRIMARY KEY(start,uid));
CREATE TABLE IF NOT EXISTS bulk_seen(fid INTEGER PRIMARY KEY REFERENCES favorites(id) ON DELETE CASCADE,
 stamp REAL NOT NULL);
CREATE TRIGGER IF NOT EXISTS sweep_direct AFTER INSERT ON observations
WHEN NOT EXISTS(SELECT 1 FROM bulk_seen WHERE fid=NEW.fid AND stamp=NEW.stamp)
BEGIN
 UPDATE sweep_lot SET
 direct=CASE WHEN NEW.status IN ('active','removed','expired','sold','absent')
 OR (NEW.status='missing' AND (SELECT json_extract(summary,'$.known') FROM watches WHERE fid=NEW.fid)='absent')
 THEN coalesce(direct,NEW.stamp) ELSE direct END,
 errors=errors+(NEW.status='error')
 WHERE start=(SELECT max(start) FROM sweep WHERE completed IS NULL)
 AND uid=(SELECT ad_id FROM favorites WHERE id=NEW.fid);
END;
"""
OPEN = """SELECT DISTINCT f.ad_id FROM favorites f JOIN membership m ON f.id=m.fid
 LEFT JOIN watches w ON f.id=w.fid WHERE m.disposition=0
 AND coalesce(json_extract(w.summary,'$.known'),'') NOT IN ('sold','removed','expired','absent')"""


async def begin(db, now):
    if await db.execute_fetchall("SELECT 1 FROM sweep WHERE completed IS NULL"):
        return
    await db.execute("DELETE FROM sweep_pages")
    await db.execute("INSERT INTO sweep VALUES(?,NULL)", (now,))
    await db.execute("""INSERT INTO sweep_lot(start,uid) SELECT ?,ad_id FROM ("""+OPEN+""")
        WHERE ad_id NOT IN (SELECT value FROM json_each(?))""", (now,json.dumps(list(favorites.blocked))))


async def start():
    global enabled, measuring_since
    import market
    async with market.connect() as db:
        # Allow local readers to keep their snapshots while a batch commits.
        path = str(market.PATH)
        if not path.startswith(("//", "\\\\")):
            try:
                await db.execute_fetchall("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                logging.warning("Не удалось включить WAL, сохранён текущий режим SQLite")
        await db.executescript(SCHEMA)
        await db.execute("BEGIN IMMEDIATE")
        await begin(db,time.time())
        await db.commit()
    measuring_since = time.time()
    enabled = True


def archived_photo(uid,url):
    import photo_ocr
    if not photo_ocr.path.exists():
        return None
    with photo_ocr.readonly(photo_ocr.path) as src:
        return src.execute("""SELECT raw,mime FROM links JOIN originals USING(hash)
                              WHERE uid=? AND url=?""",(uid,url)).fetchone()


async def gallery_batch(retry):
    import market
    now = time.time()
    async with market.connect() as db:
        jobs = await db.execute_fetchall("""SELECT g.id,g.fid,g.url,f.ad_id FROM gallery g
            JOIN favorites f ON f.id=g.fid
            WHERE (g.photo IS NULL OR g.id IN (SELECT id FROM old_previews))
              AND EXISTS(SELECT 1 FROM membership WHERE fid=g.fid AND disposition=0)
              AND g.id NOT IN (SELECT value FROM json_each(?))
              AND f.ad_id NOT IN (SELECT value FROM json_each(?))
            ORDER BY (g.photo IS NOT NULL),g.id LIMIT 8""",
            (json.dumps(list(retry)),json.dumps(list(favorites.blocked))))
    for key,fid,url,uid in jobs:
        if uid in favorites.blocked:
            continue
        cached = await asyncio.to_thread(archived_photo,uid,url)
        photo,mime = cached or await favorites.download(url)
        if photo:
            async with market.connect() as db:
                await db.execute("BEGIN IMMEDIATE")
                if await market.active(db,fid):
                    cur=await db.execute("""UPDATE gallery SET photo=?,mime=?
                        WHERE id=? AND fid=? AND url=? AND (photo IS NULL OR id IN (SELECT id FROM old_previews))
                        AND EXISTS(SELECT 1 FROM favorites WHERE id=? AND ad_id=?)""",
                        (photo,mime,key,fid,url,fid,uid))
                    if cur.rowcount:
                        await db.execute("DELETE FROM old_previews WHERE id=?",(key,))
                        await db.execute("INSERT OR REPLACE INTO media_state VALUES(?,1)",(fid,))
                await db.commit()
        else:
            retry[key]=now+1800
        if not cached:
            await asyncio.sleep(.6)
    return len(jobs)


async def gallery_worker():
    import market,shutil
    retry={}
    while True:
        try:
            if shutil.disk_usage(market.PATH.parent).free<2*1024**3:
                await asyncio.sleep(30)
                continue
            retry={k:t for k,t in retry.items() if t>time.time()}
            if not await gallery_batch(retry):
                await asyncio.sleep(3)
        except Exception:
            logging.exception("Ошибка фоновой загрузки галереи")
            await asyncio.sleep(10)


async def reconcile(page, stamp):
    if not enabled:
        return
    try:
        import market
        prices = {str(a.ad_id):a.price_byn for a in page if str(a.ad_id).isdecimal()}
        if not prices:
            return
        for attempt in range(3):
            try:
                return await apply_page(market,prices,stamp)
            except sqlite3.OperationalError as exc:
                if attempt==2 or getattr(exc,"sqlite_errorcode",0)&255 not in (5,6):
                    raise
                await asyncio.sleep(.15*(attempt+1))
    except Exception:
        logging.exception("Ошибка массовой сверки")
        return False


async def apply_page(market, prices, stamp):
        async with market.connect() as db:
            # Drop unchanged sightings before taking a write lock. Keep changes and reactivations.
            candidates = await db.execute_fetchall("""
              SELECT f.ad_id FROM json_each(?) p JOIN favorites f ON f.ad_id=p.key
              LEFT JOIN watches w ON w.fid=f.id
              LEFT JOIN sweep_lot l ON l.uid=f.ad_id AND l.start=(
                  SELECT max(start) FROM sweep WHERE completed IS NULL)
              WHERE EXISTS(SELECT 1 FROM membership WHERE fid=f.id AND disposition=0)
                AND (w.checked IS NULL OR w.checked<?)
                AND ((l.start IS NOT NULL AND l.bulk IS NULL AND l.direct IS NULL)
                  OR json_extract(w.summary,'$.status') IS NOT 'active'
                  OR (p.value>0 AND round(p.value,2) IS NOT json_extract(w.summary,'$.price')))""",
              (json.dumps({uid:v if v and math.isfinite(v) else None for uid,v in prices.items()
                           if uid not in favorites.blocked}),stamp))
            if not candidates:
                return
            prices = {uid:prices[uid] for uid, in candidates}
            await db.execute("BEGIN IMMEDIATE")
            rows = await db.execute_fetchall("""SELECT f.id,f.ad_id,f.snapshot,w.summary,w.details,w.checked
              FROM favorites f LEFT JOIN watches w ON w.fid=f.id
              WHERE f.ad_id IN (SELECT value FROM json_each(?))
              AND EXISTS(SELECT 1 FROM membership WHERE fid=f.id AND disposition=0)""",
              (json.dumps(list(prices)),))
            writes, events, confirmed = [], [], []
            for fid,uid,raw,previous,details,checked in rows:
                if uid in favorites.blocked or (checked and checked>=stamp):
                    continue
                card = json.loads(raw)
                s = json.loads(previous) if previous else dict(since=card.get("saved_at") or stamp,
                                                               price=tracking.price(card.get("price_byn")))
                amount = prices[uid]
                cents = round(amount*100) if amount and math.isfinite(amount) and amount>0 else None
                changed = cents is not None and s.get("price")!=cents/100
                if checked and stamp-checked<300 and s.get("status")=="active" and not changed:
                    confirmed.append((stamp,uid))
                    continue
                value,notice = tracking.observe(s,"active",{"price_byn":cents},stamp)
                if not details:
                    details = json.dumps(dict(published=card.get("list_time"), title=card.get("subject"),
                                              description=card.get("description")))
                writes.append((fid,stamp,json.dumps(s),details))
                confirmed.append((stamp,uid))
                if not previous or notice or changed or json.loads(previous).get("status")!="active":
                    events.append((fid,stamp,"active",value,None,notice))
            if writes:
                await db.executemany("INSERT OR REPLACE INTO bulk_seen VALUES(?,?)",
                                     [(r[0],stamp) for r in writes])
                await db.executemany("INSERT OR REPLACE INTO watches VALUES(?,?,?,?)",writes)
                await db.executemany("""INSERT INTO observations(fid,stamp,status,price,description,notice)
                                       VALUES(?,?,?,?,?,?)""",events)
            await db.executemany("""UPDATE sweep_lot SET bulk=? WHERE uid=? AND bulk IS NULL
               AND start=(SELECT max(start) FROM sweep WHERE completed IS NULL)""", confirmed)
            await db.commit()


async def report():
    import market
    async with market.connect() as db:
        now = time.time()
        since = max(measuring_since, now-900)
        rows = await db.execute_fetchall("""SELECT start,count(*),count(bulk),count(direct),
          count(coalesce(bulk,direct)),sum(errors),
          sum(CASE WHEN bulk<=start+3600 OR direct<=start+3600 THEN 1 ELSE 0 END),
          sum(CASE WHEN min(coalesce(bulk,direct),coalesce(direct,bulk))>=? THEN 1 ELSE 0 END)
          FROM sweep_lot WHERE start=(SELECT max(start) FROM sweep) GROUP BY start""",(since,))
        if not rows:
            return {}
        start_at,total,bulk,direct,done,errors,hour,recent = rows[0]
        window = max(1,now-max(start_at,since))
        elapsed = max(1,now-start_at)
        last_cycle = await db.execute_fetchall("""SELECT completed-s.start,count(*),
            sum(CASE WHEN bulk<=s.start+3600 OR direct<=s.start+3600 THEN 1 ELSE 0 END)
            FROM sweep s JOIN sweep_lot l ON s.start=l.start
            WHERE s.start=(SELECT max(start) FROM sweep WHERE completed IS NOT NULL)
            GROUP BY s.start""")
        return dict(total=total,bulk=bulk,direct=direct,done=done,errors=errors,hour=hour,
                    minutes=int(elapsed/60),speed=round(recent*3600/window),
                    window=int(window),recent=recent,
                    eta=math.ceil((total-done)*window/recent/60) if recent and window>=300 else None,
                    previous_hour=last_cycle[0][2] if last_cycle else None,
                    previous_total=last_cycle[0][1] if last_cycle else None,
                    previous=round(last_cycle[0][0]/60) if last_cycle else None)


async def advance():
    if not enabled:
        return
    import market
    async with market.connect() as db:
        rows = await db.execute_fetchall("SELECT start FROM sweep WHERE completed IS NULL")
        if not rows:
            return
        t = rows[0][0]
        missing = """SELECT uid FROM sweep_lot WHERE start=? AND bulk IS NULL AND direct IS NULL"""
        if await db.execute_fetchall("SELECT 1 FROM ("+missing+") WHERE uid IN ("+OPEN+
                ") AND uid NOT IN (SELECT value FROM json_each(?)) LIMIT 1",(t,json.dumps(list(favorites.blocked)))):
            return
        now = time.time()
        await db.execute("BEGIN IMMEDIATE")
        await db.execute("UPDATE sweep SET completed=? WHERE start=?",(now,t))
        await begin(db,now)
        await db.commit()
