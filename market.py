"""Independent observation archive for analytics profiles."""
import asyncio
import json
import logging
import time
from pathlib import Path
from statistics import mean

import httpx
from fastapi import APIRouter
import favorites
import lot_tracking as tracking
import market_retention as retention
import resale_zone as zone

PATH = Path(__file__).with_name("data") / "market.sqlite3"
router = APIRouter(prefix="/api/market")
SCHEMA = """
CREATE TABLE IF NOT EXISTS membership(
    profile TEXT NOT NULL, fid INTEGER REFERENCES favorites(id) ON DELETE CASCADE,
    PRIMARY KEY(profile,fid));
CREATE INDEX IF NOT EXISTS membership_lot ON membership(fid);
CREATE TABLE IF NOT EXISTS revisions(profile TEXT PRIMARY KEY, rev INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS market_added AFTER INSERT ON membership BEGIN
    INSERT OR IGNORE INTO revisions VALUES(NEW.profile,0);
    UPDATE revisions SET rev=rev+1 WHERE profile=NEW.profile;
END;
CREATE TRIGGER IF NOT EXISTS market_checked AFTER INSERT ON watches BEGIN
    UPDATE revisions SET rev=rev+1 WHERE profile IN (SELECT profile FROM membership WHERE fid=NEW.fid);
END;
CREATE TRIGGER IF NOT EXISTS market_photo AFTER UPDATE OF photo ON gallery BEGIN
    UPDATE revisions SET rev=rev+1 WHERE profile IN (SELECT profile FROM membership WHERE fid=NEW.fid);
END;
"""
_cache = {}


async def active(db, fid):
    return bool(await db.execute_fetchall(
        "SELECT 1 FROM membership WHERE fid=? AND disposition=0 LIMIT 1", (fid,)))


async def exclude(profile, uid, excluded):
    async with connect() as db:
        cursor = await db.execute("""UPDATE membership SET disposition=?
            WHERE profile=? AND fid=(SELECT id FROM favorites WHERE ad_id=?) AND disposition IN (0,1)""",
            (int(excluded), profile, uid))
        if not cursor.rowcount:
            from fastapi import HTTPException
            raise HTTPException(404, "Карточка уже удалена из списка")
        await db.commit()


async def clear(profile, expected):
    async with connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        stamp = time.time()
        await register_trade(db)
        rows = await db.execute_fetchall("""SELECT m.fid FROM membership m JOIN favorites f ON f.id=m.fid
            LEFT JOIN watches w ON w.fid=f.id WHERE profile=? AND disposition=0
            AND visible_trade(profile,f.snapshot,w.details)""",(profile,))
        await retention.discard(db,profile,[fid for fid, in rows],stamp+retention.WEEK)
        await db.execute("DELETE FROM scan_progress WHERE profile=?", (profile,))
        if len(rows) != expected:
            from fastapi import HTTPException
            raise HTTPException(409, "Список изменился. Обновите количество и подтвердите очистку ещё раз.")
        await db.execute("INSERT OR REPLACE INTO market_reset VALUES(?,?)", (profile, stamp))
        await db.commit()
    return stamp


def connect():
    return favorites.connect(PATH)


async def init():
    _cache.clear()
    async with connect() as db:
        await db.executescript(tracking.SCHEMA + SCHEMA)
        columns = {row[1] for row in await db.execute_fetchall("PRAGMA table_info(membership)")}
        if "disposition" not in columns:
            await db.execute("ALTER TABLE membership ADD COLUMN disposition INTEGER NOT NULL DEFAULT 0")
        # 0 tracked, 1 manually excluded, 2 legacy archive, 3 seven-day recycle bin.
        await db.executescript(retention.SCHEMA)
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS market_reset(profile TEXT PRIMARY KEY, stamp REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS observations_lot ON observations(fid);
        CREATE TRIGGER IF NOT EXISTS market_trade_changed AFTER UPDATE OF snapshot ON favorites
        WHEN NEW.snapshot IS NOT OLD.snapshot BEGIN
          UPDATE revisions SET rev=rev+1 WHERE profile IN (SELECT profile FROM membership WHERE fid=NEW.id);
        END;
        CREATE TRIGGER IF NOT EXISTS market_trade_details AFTER UPDATE OF details ON watches
        WHEN NEW.details IS NOT OLD.details BEGIN
          UPDATE revisions SET rev=rev+1 WHERE profile IN (SELECT profile FROM membership WHERE fid=NEW.fid);
        END;
        CREATE TRIGGER IF NOT EXISTS market_disposition AFTER UPDATE OF disposition ON membership BEGIN
          UPDATE revisions SET rev=rev+1 WHERE profile=NEW.profile;
        END;
        """)
        import market_archive
        await market_archive.init(db)
        await db.execute("CREATE TABLE IF NOT EXISTS old_previews(id INTEGER PRIMARY KEY)")
        await db.execute("CREATE TABLE IF NOT EXISTS media_migration(version INTEGER PRIMARY KEY)")
        if not await db.execute_fetchall("SELECT 1 FROM media_migration WHERE version=1"):
            await db.execute("INSERT OR IGNORE INTO old_previews SELECT id FROM gallery WHERE photo IS NOT NULL")
            await db.execute("INSERT INTO media_migration VALUES(1)")
        await db.execute("CREATE TABLE IF NOT EXISTS media_state(fid INTEGER PRIMARY KEY,state INTEGER NOT NULL)")
        await db.execute("""CREATE TRIGGER IF NOT EXISTS media_removed AFTER DELETE ON favorites
                          BEGIN DELETE FROM media_state WHERE fid=OLD.id; END""")
        import unread
        await unread.init(db)
        await db.commit()


async def capture(profile, card, published):
    uid = str(card["ad_id"])
    if not uid.isdecimal():
        return
    snapshot = dict(card, market=True, saved_at=time.time(), published_ts=published.timestamp(),
                    ad_link="https://www.kufar.by/item/" + uid)
    async with connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        if await db.execute_fetchall("SELECT 1 FROM market_reset WHERE profile=? AND stamp>=?",
                                     (profile, published.timestamp())):
            return False
        if await db.execute_fetchall("""SELECT 1 FROM membership m JOIN favorites f ON m.fid=f.id
                                        WHERE m.profile=? AND f.ad_id=? AND m.disposition!=0""",(profile,uid)):
            return False
        await db.execute("INSERT OR IGNORE INTO favorites(ad_id,version,snapshot) VALUES(?,?,?)",
                         (uid, uid, json.dumps(snapshot, ensure_ascii=False)))
        if zone.applies(profile):
            await db.execute("""UPDATE favorites SET snapshot=json_set(snapshot,'$.facts',json(?))
                WHERE ad_id=? AND json_extract(snapshot,'$.facts') IS NOT json(?)""",
                (json.dumps(card['facts'],ensure_ascii=False),uid,json.dumps(card['facts'],ensure_ascii=False)))
        await db.execute("""INSERT OR IGNORE INTO membership(profile,fid)
                            SELECT ?,id FROM favorites WHERE ad_id=?""", (profile, uid))
        await db.commit()
        return True


async def remove(profile):
    async with connect() as db:
        await db.execute("DELETE FROM membership WHERE profile=?", (profile,))
        await db.execute("DELETE FROM revisions WHERE profile=?", (profile,))
        await db.execute("DELETE FROM market_reset WHERE profile=?", (profile,))
        await db.execute("DELETE FROM scan_progress WHERE profile=?", (profile,))
        await db.execute("DELETE FROM favorites WHERE NOT EXISTS (SELECT 1 FROM membership WHERE fid=favorites.id)")
        await db.commit()
    _cache.pop(profile, None)


async def due(now):
    async with connect() as db:
        return await db.execute_fetchall("""SELECT id FROM favorites LEFT JOIN watches ON id=fid
            WHERE (checked IS NULL OR checked<=?) AND EXISTS
            (SELECT 1 FROM membership m WHERE m.fid=favorites.id AND disposition=0)
            ORDER BY coalesce(checked,0),id""",
            (now-tracking.INTERVAL,))




@router.get("/photos/{key}")
async def photo(key: int):
    return await tracking.read_photo(key, connect)


@router.get("/{uid}")
async def history(uid: str):
    return await tracking.read_history(uid, connect, "/api/market")


def measure(card, summary):
    first = card.get("price_byn")
    last = summary.get("price", first)
    known = summary.get("known", "unknown")
    withdrawn = known in ("sold","removed","expired","absent")
    live = known=="active" and summary.get("status")=="active"
    verified = live or withdrawn
    confirmed = known == "sold"
    possible = known == "absent" and bool(summary.get("sale"))
    end = summary.get("disappeared")
    start = card["published_ts"]
    duration = end - start if end and end >= start else None
    bucket = 4
    if (confirmed or possible) and duration is not None:
        bucket = 1 if duration < 86400 else 2 if duration < 604800 else 3 if duration < 2592000 else 5
    elif known == "expired":
        bucket = 5
    return dict(bucket=bucket, known=known, status=summary.get("status", "saved"),
                withdrawn=withdrawn, live=live, verified=verified,
                confirmed=confirmed, possible=possible, duration=duration, end=end,
                first=first, last=last, start=start, checked=summary.get("checked"))


def aggregate(ads):
    groups = [ads] + [[] for _ in range(5)]
    for ad in ads:
        groups[ad["market"]["bucket"]].append(ad)
    items = [ad["market"] for ad in ads]
    sold = [m for m in items if m["confirmed"]]

    def avg(values):
        values = [v for v in values if v is not None]
        return round(mean(values), 2) if values else None

    stats = dict(counts=list(map(len, groups)), sold=len(sold),
                 verified=sum(m["verified"] for m in items),
                 live=sum(m["live"] for m in items),
                 withdrawn=sum(m["withdrawn"] for m in items),
                 possible=sum(m["possible"] for m in items),
                 removed=sum(m["known"]=="removed" for m in items),
                 expired=sum(m["known"]=="expired" for m in items),
                 percent=round(100*len(sold)/len(items), 1) if items else None,
                 first=avg(m["first"] for m in items if m["first"]),
                 last=avg(m["last"] for m in sold if m["last"]),
                 duration=avg(m["duration"] for m in sold),
                 drop=avg(max(0, (m["first"]-m["last"])*100/m["first"])
                          for m in sold if m["first"] and m["last"]))
    return groups, stats


def closed_deals():
    import radar, sqlite3
    from contextlib import closing
    if not radar.DB.exists():
        return frozenset()
    with closing(sqlite3.connect(radar.DB.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone():
            return frozenset()
        return frozenset(uid for uid, in db.execute("""SELECT uid FROM journal
            WHERE json_extract(body,'$.stage') IN ('Куплено','Подготовка','На продаже','Продано','Упущено')"""))


def available(uid, status, closed):
    return str(uid) not in closed and status not in ('sold','removed','expired','absent')


from functools import lru_cache

# Cache decisions, never mutable cards. A change to the rule or the stored
# listing automatically gives a different key, including seller/zone changes.
@lru_cache(maxsize=8192)
def _eligibility(rule_json, raw, details, price):
    rule = json.loads(rule_json)
    card, detail = json.loads(raw), json.loads(details or '{}')
    if not zone.matches_market(rule,card,detail,{'price':price}):
        return False, False
    return True, zone.matches_area_seller(rule,card,detail)

async def dashboard(profile, tab, state):
    rule = zone.rules().get(profile,{}) if zone.applies(profile) else {}
    closed = closed_deals() if zone.applies(profile) else frozenset()
    async with connect() as db:
        await db.execute("BEGIN")
        revisions = await db.execute_fetchall("SELECT rev FROM revisions WHERE profile=?", (profile,))
        version = (revisions[0][0] if revisions else 0, favorites.revision, json.dumps(rule,sort_keys=True), closed)
        cached = _cache.get(profile)
        if not cached or cached[0] != version:
            # The revision and its cards must come from the same SQLite snapshot.
            rows = await db.execute_fetchall("""SELECT f.snapshot,w.summary,w.details,json_extract(w.details,'$.params'),m.disposition,r.expires,
                (SELECT g.id FROM gallery g WHERE g.fid=f.id AND g.photo IS NOT NULL ORDER BY g.id LIMIT 1)
                FROM membership m JOIN favorites f ON m.fid=f.id LEFT JOIN watches w ON f.id=w.fid
                LEFT JOIN recycling r ON r.profile=m.profile AND r.fid=m.fid
                WHERE m.profile=? AND m.disposition!=2 ORDER BY f.id DESC""", (profile,))
            ads = []
            prices = []
            for raw, summary, details, params, disposition, expires, cover in rows:
                card = json.loads(raw)
                if not favorites.visible(card):
                    continue
                metric = measure(card, json.loads(summary or "{}"))
                if not disposition and not expires and zone.applies(profile):
                    matches, nearby = _eligibility(version[2],raw,details,metric['last'])
                    if not matches:
                        continue
                    prices.append(metric)
                    if not nearby:
                        continue
                metric["purchase"] = not zone.applies(profile) or (
                    not disposition and not expires and available(card['ad_id'],metric['known'],closed))
                metric["excluded"] = disposition == 1
                metric["expires"] = expires
                metric["params"] = json.loads(params or "[]")
                card.update(market=metric, price_byn=metric["last"])
                if cover:
                    card["image_url"] = f"/api/market/photos/{cover}"
                card.pop("description", None)
                if metric["last"] != metric["first"]:
                    card.pop("usd", None)
                ads.append(card)
            ads.sort(key=lambda c:c["published_ts"], reverse=True)
            trash = [ad for ad in ads if ad["market"]["expires"] is not None]
            ads = [ad for ad in ads if ad["market"]["expires"] is None]
            groups, stats = aggregate([ad for ad in ads if not ad["market"]["excluded"]])
            if zone.applies(profile):
                for key in ('first','last'):
                    values = [m[key] for m in prices if m[key] and (key=='first' or m['confirmed'])]
                    stats[key] = round(mean(values),2) if values else None
            groups.append([ad for ad in ads if ad["market"]["excluded"]])
            stats["counts"].append(len(groups[-1]))
            stats["trash"] = len(trash)
            groups.append(trash)
            groups.append([ad for ad in groups[0] if ad['market']['purchase']])
            stats['purchase'] = len(groups[-1])
            # Keep existing API indexes for archived, excluded and purchase views.
            groups.append([ad for ad in groups[0] if ad["market"]["withdrawn"]])
            cached = (version, groups, stats)
            _cache[profile] = cached
    version, groups, stats = cached
    tab = tab if 0 <= tab < len(groups) else 0
    import traffic
    current_stats = dict(stats, cycle=traffic.queue.get('cycle',0))
    return dict(state, ads=groups[tab], found=len(groups[tab]), market_stats=current_stats,
                reset_at=f"market-{tab}-{hash(version)}", price_version=0)


async def register_trade(db):
    rules = zone.rules()
    def allowed(profile,raw,details):
        if not zone.applies(profile):
            return True
        return zone.visible(profile,json.loads(raw or '{}'),json.loads(details or '{}'))
    await db.create_function('visible_trade',3,allowed)
    # The two aggregates can ask about the same row consecutively.
    @lru_cache(maxsize=1)
    def buy_trade(profile,raw,details,summary):
        return not zone.applies(profile) or zone.matches_purchase(
            rules.get(profile,{}),json.loads(raw or '{}'),json.loads(details or '{}'),json.loads(summary or '{}'))
    await db.create_function('buy_trade',4,buy_trade)


async def refresh_trade(ad):
    async with connect() as db:
        raw=json.dumps(ad.trade_facts,ensure_ascii=False)
        await db.execute("""UPDATE favorites SET snapshot=json_set(snapshot,'$.facts',
            json_patch(json_extract(snapshot,'$.facts'),?)) WHERE ad_id=?
            AND json_patch(json_extract(snapshot,'$.facts'),?) IS NOT json_extract(snapshot,'$.facts')""",
            (raw,str(ad.ad_id),raw))
        await db.commit()


async def counts(purchase=False, *, include_live=False):
    async with connect() as db:
        await db.create_function("visible_lot", 1, lambda uid: uid not in favorites.blocked)
        await register_trade(db)
        if purchase:
            closed = closed_deals()
            await db.create_function('available',3,lambda profile,uid,status:
                not zone.applies(profile) or available(uid,status,closed))
            if include_live:
                rows = await db.execute_fetchall("""SELECT profile,
                    sum(CASE WHEN available(profile,ad_id,json_extract(w.summary,'$.known'))
                        AND buy_trade(profile,f.snapshot,w.details,w.summary) THEN 1 ELSE 0 END),
                    sum(CASE WHEN json_extract(w.summary,'$.known')='active'
                        AND json_extract(w.summary,'$.status')='active'
                        AND buy_trade(profile,f.snapshot,w.details,w.summary) THEN 1 ELSE 0 END)
                    FROM membership m JOIN favorites f ON m.fid=f.id LEFT JOIN watches w ON w.fid=f.id
                    WHERE disposition=0 AND visible_lot(ad_id) GROUP BY profile""")
                return ({k:n for k,n,_ in rows},{k:n for k,_,n in rows})
            return dict(await db.execute_fetchall("""SELECT profile,count(*) FROM membership m
                JOIN favorites f ON m.fid=f.id LEFT JOIN watches w ON w.fid=f.id
                WHERE disposition=0 AND visible_lot(ad_id)
                AND available(profile,ad_id,json_extract(w.summary,'$.known'))
                AND buy_trade(profile,f.snapshot,w.details,w.summary) GROUP BY profile"""))
        return dict(await db.execute_fetchall("""SELECT profile,count(*) FROM membership m
            JOIN favorites f ON m.fid=f.id LEFT JOIN watches w ON w.fid=f.id
            WHERE disposition=0 AND visible_lot(ad_id) AND buy_trade(profile,f.snapshot,w.details,w.summary) GROUP BY profile"""))
