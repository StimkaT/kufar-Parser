"""Short-lived, reversible deletion of the analytics store only."""
import asyncio
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
import market
import favorites
from config import load_config

router = APIRouter(prefix="/api/analytics-reset")
_requests = {}
_active = None


def require_ui(request):
    if request.headers.get("x-kufar") != "2":
        raise HTTPException(403, "Недопустимый запрос")


def analytics_profiles():
    return {q["profile"] for q in load_config()["queries"] if q["profile"].startswith("mkt_")}


@router.post("/prepare-filter")
async def prepare_filter(request: Request, body: dict):
    require_ui(request)
    profile = body.get("profile")
    if not isinstance(profile, str) or profile not in analytics_profiles():
        raise HTTPException(400, "Выберите существующий фильтр аналитики.")
    return issue_request(profile)


@router.post("/prepare")
async def prepare(request: Request, body: dict | None = None):
    require_ui(request)
    if body:
        raise HTTPException(400, "Для отдельного фильтра используйте prepare-filter.")
    return issue_request(None)


def issue_request(profile):
    now = time.monotonic()
    for key, (stamp, _) in list(_requests.items()):
        if now - stamp > 120:
            _requests.pop(key, None)
    key = uuid.uuid4().hex
    _requests[key] = (now, profile)
    return {"operation": key}


async def clear_in_transaction(db, profiles, target=None):
    await db.execute("BEGIN IMMEDIATE")
    stamp = time.time()
    if target is not None:
        if target not in profiles:
            raise ValueError("Unknown analytics profile")
        # Save ids before removing memberships. Shared lots retain their entire history.
        await db.execute("CREATE TEMP TABLE reset_ids(fid INTEGER PRIMARY KEY)")
        await db.execute("INSERT INTO reset_ids SELECT fid FROM membership WHERE profile=?", (target,))
        count = (await db.execute_fetchall("SELECT count(*) FROM reset_ids"))[0][0]
        await db.execute("INSERT OR REPLACE INTO market_reset VALUES(?,?)", (target, stamp))
        await db.execute("CREATE TABLE IF NOT EXISTS reset_profiles(profile TEXT PRIMARY KEY)")
        await db.execute("INSERT OR IGNORE INTO reset_profiles VALUES(?)", (target,))
        await db.execute("DELETE FROM membership WHERE profile=?", (target,))
        await db.execute("""DELETE FROM favorites WHERE id IN (SELECT fid FROM reset_ids)
                            AND NOT EXISTS (SELECT 1 FROM membership WHERE fid=favorites.id)""")
        for table in ("scan_progress", "unread_lots", "feed_scans"):
            await db.execute(f"DELETE FROM {table} WHERE profile=?", (target,))
        await db.execute("UPDATE revisions SET rev=rev+1 WHERE profile=?", (target,))
        return count, stamp
    profiles.update(row[0] for row in await db.execute_fetchall("SELECT DISTINCT profile FROM membership"))
    if any(not p.startswith("mkt_") for p in profiles):
        raise ValueError("Unexpected analytics profile")
    count = (await db.execute_fetchall("SELECT count(*) FROM favorites"))[0][0]
    await db.executemany("INSERT OR REPLACE INTO market_reset VALUES(?,?)",
                         [(p, stamp) for p in profiles])
    await db.execute("DELETE FROM membership")
    await db.execute("DELETE FROM favorites")
    await db.execute("DELETE FROM scan_progress")
    await db.execute("DELETE FROM unread_lots WHERE profile GLOB 'mkt_*'")
    await db.execute("DELETE FROM feed_scans WHERE profile GLOB 'mkt_*'")
    await db.execute("UPDATE revisions SET rev=rev+1")
    return count, stamp


async def run(op):
    global _active
    try:
        profiles = analytics_profiles()
        target = op["profile"]
        if target is not None:
            profiles.intersection_update({target})
        if market.PATH.resolve() == favorites.PATH.resolve():
            raise ValueError("Analytics must use its own database")
        async with market.connect() as db:
            try:
                count, stamp = await clear_in_transaction(db, profiles, target)
                op["ready_at"] = time.monotonic()
                op["ready"].set_result(count)
                try:
                    commit = await asyncio.wait_for(op["decision"], 8)
                except asyncio.TimeoutError:
                    commit = False
                if not commit:
                    await db.rollback()
                    return False
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        for profile in profiles:
            market._cache.pop(profile, None)
        import app
        for profile in profiles:
            if profile in app.states:
                app.states[profile].update(found=0, ads=[], progress=None,
                    reset_at=datetime.fromtimestamp(stamp,timezone.utc).isoformat())
        return True
    except Exception:
        if not op["ready"].done():
            op["ready"].set_exception(HTTPException(409,"Не удалось начать очистку. Данные сохранены."))
        return False
    finally:
        _active = None


@router.post("/stage")
async def stage(request: Request, body: dict):
    global _active
    require_ui(request)
    key = str(body.get("operation",""))
    stamp, profile = _requests.pop(key, (None, None))
    if (stamp is None or not 10 <= time.monotonic()-stamp <= 120 or _active
            or profile != body.get("profile")):
        raise HTTPException(409,"Повторите подтверждение очистки.")
    loop = asyncio.get_running_loop()
    op = dict(key=key,profile=profile,ready=loop.create_future(),decision=loop.create_future())
    _active = op
    op["task"] = asyncio.create_task(run(op))
    return {"count":await asyncio.shield(op["ready"])}


@router.post("/finish")
async def finish(request: Request, body: dict):
    require_ui(request)
    op = _active
    if not op or op["key"] != body.get("operation") or "ready_at" not in op or op["decision"].done():
        raise HTTPException(409,"Окно подтверждения закрыто. Обновите список.")
    commit = body.get("commit") is True
    if commit and time.monotonic()-op["ready_at"] < 3:
        raise HTTPException(409,"Время для отката ещё не истекло.")
    op["decision"].set_result(commit)
    return {"committed":await asyncio.shield(op["task"])}
