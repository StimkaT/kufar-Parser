"""Walk older pages for running market filters, independently of new-ad checkpoints."""
import asyncio
import hashlib
import json
import logging
import time

import httpx

import market
import traffic

_active = {}
FIELDS = ("section", "subcategory", "category", "category_params", "region", "area",
          "query_text", "only_free")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def register(profile, scope, stop):
    owner = asyncio.current_task()
    fields = FIELDS if scope.get("resale") else FIELDS + ("min_price_byn", "max_price_byn")
    query = {k:scope[k] for k in fields if scope.get(k) is not None}
    key = digest(json.dumps(query,sort_keys=True))
    _active[owner,profile,key] = (query,stop)


def unregister():
    owner = asyncio.current_task()
    for entry in list(_active):
        if entry[0] is owner:
            del _active[entry]


def groups():
    result = {}
    for (owner,profile,key),(query,stop) in list(_active.items()):
        if owner.done() or (stop and stop.is_set()):
            _active.pop((owner,profile,key),None)
            continue
        result.setdefault(key,(query,set()))[1].add(profile)
    return result


async def choose():
    active = groups()
    if not active:
        return
    async with market.connect() as db:
        rows = await db.execute_fetchall("""SELECT l.start,m.profile,
            min(coalesce(json_extract(f.snapshot,'$.published_ts'),0)),count(*)
            FROM sweep_lot l JOIN favorites f ON f.ad_id=l.uid
            JOIN membership m ON m.fid=f.id
            WHERE l.start=(SELECT max(start) FROM sweep WHERE completed IS NULL)
            AND l.direct IS NULL AND l.bulk IS NULL AND m.disposition=0
            GROUP BY l.start,m.profile""")
        if not rows:
            return
        start = rows[0][0]
        pending = {p:(stamp,n) for _,p,stamp,n in rows}
        saved = {k:r for k,*r in await db.execute_fetchall(
            "SELECT scope,cursor,visited,finished,attempts,ready,touched FROM sweep_pages WHERE start=?",
            (start,))}
    choices = []
    for key,(query,profiles) in active.items():
        targets = profiles & pending.keys()
        if not targets:
            continue
        cursor,seen,finished,attempts,ready,touched = saved.get(key,(None,"[]",0,0,0,0))
        if finished or ready>time.time():
            continue
        choices.append((touched,-sum(pending[p][1] for p in targets),key,query,
                        cursor,json.loads(seen),attempts,min(pending[p][0] for p in targets)))
    if choices:
        return start,min(choices)


async def step(client):
    job = await choose()
    if not job:
        return False
    start,(_,_,key,query,cursor,seen,attempts,oldest) = job
    finished = False
    ready = 0
    try:
        # _page commits the observations before returning the next cursor.
        page,following = await client._page(query,100,cursor,sweep=True)
        from main import parse_timestamp
        dates = [parse_timestamp(ad.list_time) for ad in page]
        too_old = oldest and all(dt and dt.timestamp()<oldest-60 for dt in dates)
        mark = digest(str(following))
        finished = bool(not page or not following or too_old or mark in seen or len(seen)>=499)
        if not finished:
            seen.append(mark)
            cursor = following
        attempts = 0
    except Exception as exc:
        attempts += 1
        status = exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else None
        logging.warning("Сверка выдачи %s, попытка %d — %s, HTTP %s",
                        key[:10],attempts,type(exc).__name__,status or "-")
        # At most one restart per scope if a stored cursor expires.
        if status in (400,410,422):
            if cursor and "restarted" not in seen:
                cursor,seen = None,["restarted"]
            else:
                finished = True
        ready = time.time()+min(900,30*2**min(5,attempts-1))
    async with market.connect() as db:
        await db.execute("""INSERT OR REPLACE INTO sweep_pages
            (scope,start,cursor,visited,finished,attempts,ready,touched)
            SELECT ?,?,?,?,?,?,?,? WHERE EXISTS(
                SELECT 1 FROM sweep WHERE start=? AND completed IS NULL)""",
            (key,start,cursor,json.dumps(seen),int(finished),attempts,ready,time.time(),start))
        await db.commit()
    return True


async def worker():
    from config import Settings
    from kufar_client import KufarClient
    client = KufarClient(proxy=Settings().proxy_url)
    try:
        while True:
            await asyncio.sleep(3)
            try:
                gate = traffic.gates.get("search")
                if gate and gate.resume<=time.time():
                    await step(client)
            except Exception as exc:
                logging.warning("Приостановлена сверка выдачи — %s", type(exc).__name__)
                await asyncio.sleep(30)
    finally:
        await client.close()
