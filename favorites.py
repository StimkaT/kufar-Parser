"""Persistent snapshots independent of search workers and filter settings."""
import json
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
import httpx
from fastapi import APIRouter, HTTPException, Response

PATH = Path(__file__).with_name("data") / "favorites.sqlite3"
router = APIRouter(prefix="/api/favorites")
blocked = frozenset()
revision = 0


def set_blocked(ids):
    global blocked, revision
    ids = frozenset(ids)
    if ids != blocked:
        blocked = ids
        revision += 1


def visible(card):
    return str(card["ad_id"]) not in blocked


async def refresh_blocks(db):
    set_blocked(uid for uid, in await db.execute_fetchall("SELECT ad_id FROM negative WHERE active=1"))


async def saved_card(uid):
    async with connect() as db:
        rows = await db.execute_fetchall("SELECT snapshot FROM favorites WHERE ad_id=?", (uid,))
        return json.loads(rows[0][0]) if rows else None


@asynccontextmanager
async def connect(path=None):
    path = path or PATH
    path.parent.mkdir(exist_ok=True)
    async with aiosqlite.connect(path, timeout=15) as db:
        await db.execute("PRAGMA foreign_keys=ON")
        await db.execute("""CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ad_id TEXT UNIQUE NOT NULL,
            version TEXT NOT NULL, snapshot TEXT NOT NULL, photo BLOB, mime TEXT)""")
        if path == PATH:
            await db.execute("""CREATE TABLE IF NOT EXISTS negative (
                ad_id TEXT PRIMARY KEY REFERENCES favorites(ad_id) ON DELETE CASCADE,
                active INTEGER NOT NULL)""")
            await db.execute("""CREATE TABLE IF NOT EXISTS favorite_rate (
                ad_id TEXT PRIMARY KEY REFERENCES favorites(ad_id) ON DELETE CASCADE,
                minutes INTEGER NOT NULL)""")
            await db.execute("""CREATE TABLE IF NOT EXISTS favorite_defaults (
                id INTEGER PRIMARY KEY CHECK(id=1), minutes INTEGER NOT NULL)""")
        yield db


async def read(include_cards, negative=False):
    async with connect() as db:
        columns = "ad_id,version" + (",snapshot" if include_cards else "")
        await refresh_blocks(db)
        where = "IN (SELECT ad_id FROM negative WHERE active=1)" if negative else "NOT IN (SELECT ad_id FROM negative)"
        rows = await db.execute_fetchall(f"SELECT {columns} FROM favorites WHERE ad_id {where} ORDER BY id DESC")
    versions = {row[0]:row[1] for row in rows}
    feed = None
    if include_cards:
        import hashlib
        revision = hashlib.sha256("".join(versions.values()).encode()).hexdigest()
        feed = dict(ads=[json.loads(row[2]) for row in rows], found=len(rows),
                    reset_at=("negative-" if negative else "favorites-") + revision, favorites=True)
    return versions, feed


async def check_photo_host(request):
    import re
    url = request.url
    if (url.scheme != "https" or url.port or url.userinfo
            or not re.fullmatch(r"rms[0-9]*\.kufar\.by", url.host)):
        raise httpx.InvalidURL("Unexpected photo host")


async def download(url):
    if not url:
        return None, None
    try:
        target = httpx.URL(url)
        async with httpx.AsyncClient(timeout=6, follow_redirects=True, max_redirects=3,
                                     event_hooks={"request": [check_photo_host]}) as client:
            async with client.stream("GET", target) as r:
                r.raise_for_status()
                mime = r.headers.get("content-type","").split(";")[0]
                if mime not in {"image/jpeg","image/png","image/webp","image/avif","image/gif"}:
                    return None, None
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 64000000:
                        return None, None
                return bytes(data), mime
    except (httpx.HTTPError, httpx.InvalidURL):
        return None, None


async def save(ad, source, negative=False):
    uid = str(ad["ad_id"])
    version = uuid.uuid4().hex
    photo, mime = (None, None) if ad.get("saved_at") else await download(ad.get("image_url"))
    card = dict(ad, saved_at=time.time(), saved_source=source, ad_link="https://www.kufar.by/item/" + uid)
    if photo:
        card["image_url"] = f"/api/favorites/{uid}/photo?v={version}"
    async with connect() as db:
        await db.execute("""INSERT INTO favorites(ad_id,version,snapshot,photo,mime)
            VALUES(?,?,?,?,?) ON CONFLICT(ad_id) DO NOTHING""",
            (uid,version,json.dumps(card,ensure_ascii=False),photo,mime))
        if negative:
            await db.execute("INSERT OR REPLACE INTO negative VALUES (?,1)", (uid,))
            await db.execute("UPDATE favorites SET version=? WHERE ad_id=?", (version,uid))
        else:
            await db.execute("DELETE FROM negative WHERE ad_id=?", (uid,))
        await db.commit()
        await refresh_blocks(db)
        rows = await db.execute_fetchall("SELECT version,photo IS NOT NULL FROM favorites WHERE ad_id=?", (uid,))
    if not rows:
        raise HTTPException(409, "Избранное изменилось")
    return {"version":rows[0][0], "photo_saved":bool(rows[0][1])}


@router.get("/{uid}/photo")
async def image(uid: str):
    async with connect() as db:
        rows = await db.execute_fetchall("SELECT photo,mime FROM favorites WHERE ad_id=?", (uid,))
    if not rows or not rows[0][0]:
        raise HTTPException(404)
    return Response(content=rows[0][0], media_type=rows[0][1],
                    headers={"X-Content-Type-Options":"nosniff"})


@router.delete("/{uid}")
async def remove(uid: str, version: str):
    async with connect() as db:
        await db.execute("DELETE FROM favorites WHERE ad_id=? AND version=? AND ad_id NOT IN (SELECT ad_id FROM negative)", (uid,version))
        await db.commit()
    return {"ok":True}


@router.delete("/{uid}/negative")
async def restore(uid: str):
    async with connect() as db:
        # Keep the snapshot and price history dormant until explicitly liked again.
        await db.execute("UPDATE negative SET active=0 WHERE ad_id=?", (uid,))
        await db.commit()
        await refresh_blocks(db)
    return {"ok": True}
