"""Half-hour observations of saved Kufar listings."""
import asyncio
import json
import logging
import time

import httpx
from fastapi import APIRouter, HTTPException, Response

import favorites
import resale

import traffic

router = APIRouter(prefix="/api/tracking")
INTERVAL = 1800
SCHEMA = """
CREATE TABLE IF NOT EXISTS watches(
    fid INTEGER PRIMARY KEY REFERENCES favorites(id) ON DELETE CASCADE,
    checked REAL NOT NULL, summary TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS observations(
    id INTEGER PRIMARY KEY AUTOINCREMENT, fid INTEGER REFERENCES favorites(id) ON DELETE CASCADE,
    stamp REAL NOT NULL, status TEXT, price REAL, description TEXT, notice TEXT);
CREATE INDEX IF NOT EXISTS obs_fid ON observations(fid,id);
CREATE TABLE IF NOT EXISTS gallery(
    id INTEGER PRIMARY KEY, fid INTEGER REFERENCES favorites(id) ON DELETE CASCADE,
    url TEXT, photo BLOB, mime TEXT, UNIQUE(fid,url));
"""


async def init():
    async with favorites.connect() as db:
        await db.executescript(SCHEMA)


def price(value):
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    return value if type(value) in (int, float) and value >= 0 else None


def classify(item):
    status = str(item.get("status", "")).lower()
    if item.get("is_sold") is True or status == "sold":
        return "sold"
    if status in ("expired", "timed_out"):
        return "expired"
    if item.get("is_active") is False or status in ("removed", "deleted", "inactive", "archived"):
        return "removed"
    if status and status not in ("active", "published"):
        return "error"
    return "active" if item.get("subject") else "error"


async def fetch(client, uid):
    try:
        item = await resale.item_data(client, uid)
        return classify(item), item
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429 and "items" in traffic.gates:
            return "limited", {}
        if exc.response.status_code in (404, 410):
            return "missing", {}
        return "error", {"reason": f"Kufar вернул HTTP {exc.response.status_code}"}
    except httpx.TimeoutException:
        return "error", {"reason": "Время ожидания ответа Kufar истекло"}
    except httpx.HTTPError:
        return "error", {"reason": "Нет связи с Kufar"}
    except (KeyError, TypeError, ValueError, AttributeError):
        return "error", {"reason": "Не удалось прочитать данные объявления"}


def observe(summary, status, item, stamp):
    old = summary.get("known")
    notices = []
    summary["checked"] = stamp
    if status == "missing":
        summary["misses"] = summary.get("misses", 0) + 1
        if summary["misses"] >= 2:
            status = old if old in ("sold", "removed", "expired") else "absent"
    elif status != "error":
        summary["misses"] = 0

    value = None
    if status == "active":
        if old in ("sold", "removed", "absent", "expired"):
            notices.append("Снова в продаже")
        summary.update(active_at=stamp, disappeared=None, sale=None)
        raw = price(item.get("price_byn"))
        if raw is not None:
            value = round(raw / 100, 2)
            previous = summary.get("price")
            if previous is not None:
                delta = round(value - previous, 2)
                summary["delta"] = delta
                summary["previous"] = previous
                if delta:
                    notices.append(f"Цена {delta:+g} BYN → {value:g} BYN")
            summary["price"] = value
    elif status in ("removed", "sold", "absent", "expired"):
        if status in ("expired", "removed"):
            summary["sale"] = None
        if not summary.get("disappeared"):
            summary["disappeared"] = summary.get("first_missing") or stamp
        if status != old:
            notices.append({"removed": "Снято с публикации", "sold": "Продано",
                            "expired": "Истёк срок размещения", "absent": "Объявление недоступно"}[status])
        if status == "sold" or (status == "absent" and summary.get("active_at")):
            summary["sale"] = [summary.get("active_at"), summary["disappeared"]]
    if status == "missing":
        summary["first_missing"] = stamp
    elif status != "error":
        summary["first_missing"] = None
        summary["known"] = status
    summary["status"] = status
    return value, " · ".join(notices)


def display_value(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, list):
        return ", ".join(filter(None, map(display_value, value)))
    if isinstance(value, dict):
        return next((display_value(value[key]) for key in ("vl","label","name","value","v")
                     if key in value and display_value(value[key])), "")
    return str(value).strip()


def specifications(item):
    result = {}
    for field in item.get("ad_parameters") or []:
        if not isinstance(field, dict):
            continue
        label = display_value(field.get("pl")) or display_value(field.get("p"))
        value = display_value(field.get("vl")) or display_value(field.get("v"))
        if label and value:
            values = result.setdefault(label, [])
            if value not in values:
                values.append(value)
    return {key:", ".join(values) for key,values in result.items()}


def archive(details, item):
    from rating_policy import seller_data
    details.update(seller_data(item))
    if item.get("body"):
        details["complete"] = True
    if item.get("ad_parameters") or item.get("category") or "company_ad" in item:
        facts = details.setdefault("facts", {})
        import resale_zone
        facts.update(resale_zone.metadata(item))
        attrs = facts.setdefault("params", {})
        attrs.update({p["p"]:p["v"] for p in item.get("ad_parameters") or []
                      if isinstance(p,dict) and p.get("p") and p.get("v") is not None})
        for key in ("region","area"):
            if key in attrs:
                facts[key+"_code"] = str(attrs[key])
        category = item.get("category") or item.get("cat") or item.get("category_id")
        if isinstance(category,(int,str)) and str(category).isdecimal():
            facts["category"] = str(category)
        if str(item.get("company_ad")).lower() in ("true","false","1","0"):
            facts["is_company"] = str(item["company_ad"]).lower() in ("true","1")
            facts["private_confirmed"] = not facts["is_company"]
    if item.get("subject"):
        details["title"] = item["subject"]
    if item.get("list_time") and not details.get("published"):
        details["published"] = item["list_time"]
    params = specifications(item)
    if params:
        # Keep older values when a later listing only returns a subset.
        values = dict(details.get("params") or [])
        values.update(params)
        details["params"] = [[key, value] for key, value in values.items()]
    body = item.get("body")
    if body and body != details.get("description"):
        details["description"] = body
        return body
    return None


async def check(client, fid, connect=favorites.connect, still_active=None, *, result=None, expected_uid=None,
                defer_media=False):
    async with connect() as db:
        rows = await db.execute_fetchall("""SELECT ad_id,snapshot,summary,details
            FROM favorites LEFT JOIN watches ON fid=favorites.id WHERE favorites.id=?""", (fid,))
    if not rows:
        return
    uid, snapshot, previous, saved = rows[0]
    if expected_uid is not None and uid != expected_uid:
        return
    card = json.loads(snapshot)
    stamp = time.time()
    summary = json.loads(previous) if previous else dict(
        since=card.get("saved_at") or stamp, price=price(card.get("price_byn")))
    if not previous and card.get("market"):
        summary.update(known="active", active_at=summary["since"])
    details = json.loads(saved) if saved else dict(
        published=card.get("list_time"), title=card.get("subject"), description=card.get("description"))
    status, item = result if result is not None else await fetch(client, uid)
    if status == "limited":
        return
    value, notice = observe(summary, status, item, stamp)
    body = archive(details, item)
    async with connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        if still_active and not await still_active(db, fid):
            return
        if not await db.execute_fetchall("""SELECT 1 FROM favorites LEFT JOIN watches ON fid=favorites.id
                WHERE favorites.id=? AND ad_id=? AND (checked IS NULL OR checked<=?)""",(fid,uid,stamp)):
            return
        await db.execute("INSERT OR REPLACE INTO watches VALUES(?,?,?,?)",
                         (fid, stamp, json.dumps(summary), json.dumps(details)))
        await db.execute("""INSERT INTO observations(fid,stamp,status,price,description,notice)
                          VALUES(?,?,?,?,?,?)""", (fid,stamp,status,value,body,notice))
        import market
        analytical = connect is market.connect
        if not saved and str(card.get("image_url") or "").startswith("https://"):
            await db.execute("INSERT OR IGNORE INTO gallery(fid,url) VALUES(?,?)",
                             (fid,card["image_url"]))
        for image in item.get("images") or []:
            if isinstance(image, dict) and image.get("path"):
                url = "https://rms.kufar.by/v1/gallery/" + image["path"].lstrip("/")
                await db.execute("INSERT OR IGNORE INTO gallery(fid,url) VALUES(?,?)", (fid,url))
        await db.commit()
        if analytical and defer_media:
            # gallery contains durable jobs; only the background monitor defers them.
            return True
        pending = await db.execute_fetchall("""SELECT id,url FROM gallery WHERE fid=? AND
            (photo IS NULL OR id IN (SELECT id FROM old_previews))""" if analytical else
            "SELECT id,url FROM gallery WHERE fid=? AND photo IS NULL", (fid,))
    for key, url in pending:
        photo, mime = await favorites.download(url)
        if photo:
            async with connect() as db:
                await db.execute("UPDATE gallery SET photo=?,mime=? WHERE id=? AND fid=?", (photo,mime,key,fid))
                if analytical:
                    await db.execute("DELETE FROM old_previews WHERE id=?", (key,))
                    await db.execute("INSERT OR REPLACE INTO media_state SELECT fid,1 FROM gallery WHERE id=? AND fid=?",(key,fid))
                await db.commit()
    return True


async def due(now):
    async with favorites.connect() as db:
        rows = await db.execute_fetchall("""SELECT id FROM favorites LEFT JOIN watches ON id=fid
            WHERE checked IS NULL OR checked<=? ORDER BY checked,id""", (now-INTERVAL,))
    return [row[0] for row in rows]




@router.get("")
async def summaries():
    async with favorites.connect() as db:
        rows = await db.execute_fetchall("""SELECT ad_id,summary FROM watches
                                        JOIN favorites ON favorites.id=fid WHERE ad_id NOT IN (SELECT ad_id FROM negative)""")
        notices = await db.execute_fetchall("""SELECT o.id, f.ad_id, f.snapshot, o.notice
            FROM observations o JOIN favorites f ON f.id=o.fid
            WHERE f.ad_id NOT IN (SELECT ad_id FROM negative) AND o.notice!='' AND o.stamp>=? ORDER BY o.id""", (time.time()-INTERVAL,))
    return dict(items={uid:json.loads(s) for uid,s in rows},
                events=[[key,uid,json.loads(s).get("subject"),msg] for key,uid,s,msg in notices])


@router.get("/photos/{key}")
async def photo(key: int):
    return await read_photo(key, favorites.connect)


async def read_photo(key, connect):
    async with connect() as db:
        rows = await db.execute_fetchall("SELECT photo,mime FROM gallery WHERE id=? AND photo IS NOT NULL", (key,))
    if not rows:
        raise HTTPException(404)
    return Response(content=rows[0][0], media_type=rows[0][1],
                    headers={"X-Content-Type-Options":"nosniff","Cache-Control":"no-store"})


@router.get("/{uid}")
async def history(uid: str):
    return await read_history(uid, favorites.connect, "/api/tracking")


async def read_history(uid, connect, prefix):
    async with connect() as db:
        rows = await db.execute_fetchall("""SELECT id,snapshot,summary,details,photo IS NOT NULL
            FROM favorites LEFT JOIN watches ON fid=id WHERE ad_id=?""", (uid,))
        if not rows:
            raise HTTPException(404)
        fid, raw, summary, details, cover = rows[0]
        events = await db.execute_fetchall("""SELECT stamp,status,price,description,notice
            FROM observations WHERE fid=? ORDER BY id""", (fid,))
        photos = await db.execute_fetchall("""SELECT id, photo IS NOT NULL FROM gallery
            WHERE fid=? ORDER BY id""", (fid,))
    card = json.loads(raw)
    urls = [f"{prefix}/photos/{key}" for key,ok in photos if ok]
    if cover and (not urls or not photos[0][1]):
        urls.insert(0, card["image_url"])
    return dict(card=card, summary=json.loads(summary or "{}"), details=json.loads(details or "{}"),
                events=events, photos=urls, pending=sum(not ok for _,ok in photos))
