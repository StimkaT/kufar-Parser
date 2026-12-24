"""One queue for analytics and favorites, keyed by listing ID."""
import asyncio
import logging
import time

import httpx
from fastapi import APIRouter, HTTPException
import favorites
import lot_tracking as tracking
import market
import traffic


router = APIRouter()
_pending = {}
_wake = None


def finish(uid, status):
    future = _pending.pop(uid, None)
    if future and not future.done():
        future.set_result(status)


@router.post("/api/tracking/{uid}/refresh")
async def refresh_lot(uid: str):
    if not uid.isascii() or not uid.isdecimal() or len(uid)>20 or uid in favorites.blocked:
        raise HTTPException(404, "Лот недоступен")
    if _wake is None:
        raise HTTPException(503, "Очередь проверок сейчас недоступна")
    future = _pending.get(uid)
    if future is None:
        gate = traffic.gates["items"]
        if gate.resume > time.time():
            raise HTTPException(429, f"Пауза Kufar. Повторите через {int(gate.resume-time.time())+1} с")
        future = asyncio.get_running_loop().create_future()
        _pending[uid] = future
        _wake.set()
    try:
        status = await asyncio.wait_for(asyncio.shield(future), 90)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Проверка ещё в очереди. Результат появится на карточке")
    if status == "limited":
        delay = max(1, int(traffic.gates["items"].resume-time.time())+1)
        raise HTTPException(429, f"Лимит Kufar. Пауза {delay} с")
    if status == "gone":
        raise HTTPException(404, "Лот больше не доступен для проверки")
    if isinstance(status, tuple):
        raise HTTPException(502, status[1])
    if status == "error":
        raise HTTPException(502, "Не удалось получить данные объявления от Kufar")
    if status == "failed":
        raise HTTPException(503, "Проверка прервана. Проверьте журнал приложения")
    return {"status": status}


async def retained(db, fid):
    return bool(await db.execute_fetchall(
        "SELECT 1 FROM membership WHERE fid=? AND disposition!=2 LIMIT 1", (fid,)))


_retry_times = {}


async def rates(db):
    rows = await db.execute_fetchall("SELECT minutes FROM favorite_defaults")
    return (rows[0][0] if rows else 3), dict(await db.execute_fetchall(
        "SELECT ad_id,minutes FROM favorite_rate"))


@router.put("/api/favorite-rate")
async def change_rate(minutes: int, uid: str = ""):
    if minutes < 0 or minutes > 1440 or (not uid and not minutes):
        raise HTTPException(422, "Укажите от 1 до 1440 минут")
    async with favorites.connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        if not uid:
            await db.execute("INSERT OR REPLACE INTO favorite_defaults VALUES(1,?)", (minutes,))
        elif not await db.execute_fetchall("""SELECT 1 FROM favorites WHERE ad_id=?
                AND ad_id NOT IN (SELECT ad_id FROM negative)""", (uid,)):
            raise HTTPException(404, "Лот больше не в избранном")
        elif minutes:
            await db.execute("INSERT OR REPLACE INTO favorite_rate VALUES(?,?)", (uid,minutes))
        else:
            await db.execute("DELETE FROM favorite_rate WHERE ad_id=?", (uid,))
        await db.commit()
    if _wake:
        _wake.set()
    return {"minutes": minutes}


async def rate_status():
    async with favorites.connect() as db:
        default, custom = await rates(db)
        ready = await db.execute_fetchall("SELECT 1 FROM sqlite_master WHERE type='table' AND name='watches'")
        source = "favorites LEFT JOIN watches ON fid=favorites.id" if ready else "favorites"
        column = "checked" if ready else "NULL"
        rows = await db.execute_fetchall(f"""SELECT ad_id,{column} FROM {source}
            WHERE ad_id NOT IN (SELECT ad_id FROM negative)""")
    gate = traffic.gates.get("items")
    now = time.time()
    items = {}
    for uid, stamp in rows:
        minutes = custom.get(uid)
        due = (stamp or 0) + (minutes or default)*60
        retry = _retry_times.get(uid,0)
        items[uid] = dict(minutes=minutes, due=retry or due, retry=retry,
                          manual=uid in _pending)
    return dict(minutes=default, now=now, pause=gate.resume if gate else 0,
                available=gate.next if gate else 0, items=items)


class Inventory(dict):
    def __init__(self):
        super().__init__()
        self.periods = {}
        self.categories = {}
        self.coverage = {}
        self.completed = set()
        self.pending = set()
        self.confirm = set()


async def inventory(manual=None):
    lots = Inventory()
    for analytical,connect in ((True,market.connect),(False,favorites.connect)):
        sql = """SELECT ad_id,id,checked,json_extract(summary,'$.misses')
                 FROM favorites LEFT JOIN watches ON fid=favorites.id"""
        if analytical:
            condition = "disposition=0" if manual is None else "disposition!=2"
            sql += f" WHERE EXISTS (SELECT 1 FROM membership WHERE fid=favorites.id AND {condition})"
        else:
            sql += " WHERE ad_id NOT IN (SELECT ad_id FROM negative)"
        async with connect() as db:
            if manual is None:
                sql += """ AND coalesce(json_extract(summary,'$.known'),'')
                       NOT IN ('sold','removed','expired','absent')"""
            if analytical and manual is None:
                import bulk_check
                if bulk_check.enabled:
                    # Count each profile membership, but schedule a shared ID only once.
                    by_profile = {}
                    members = await db.execute_fetchall("""
                        SELECT m.fid,f.ad_id,m.profile,l.start,coalesce(l.bulk,l.direct)
                        FROM membership m JOIN favorites f ON f.id=m.fid
                        LEFT JOIN sweep_lot l ON l.uid=f.ad_id AND l.start=(
                          SELECT max(start) FROM sweep WHERE completed IS NULL)
                        WHERE m.disposition=0""")
                    for fid,uid,key,start,done in members:
                        if start is None or uid in favorites.blocked:
                            continue
                        (lots.completed if done is not None else lots.pending).add(uid)
                        counts = by_profile.setdefault(key,[0,0])
                        counts[0] += int(done is not None)
                        counts[1] += 1
                    lots.coverage = {k:a/b for k,(a,b) in by_profile.items()}
                    for fid,uid,key,_,_ in members:
                        if uid in lots.pending and lots.coverage[key]<lots.coverage.get(lots.categories.get(fid),2):
                            lots.categories[fid] = key
                else:
                    lots.categories = dict(await db.execute_fetchall(
                        "SELECT fid,min(profile) FROM membership WHERE disposition=0 GROUP BY fid"))
            if not analytical:
                default, custom = await rates(db)
            if manual is not None:
                sql += " AND ad_id=?"
            for uid,fid,checked,misses in await db.execute_fetchall(sql, (manual,) if manual is not None else ()):
                if analytical and misses == 1 and uid in lots.pending:
                    lots.confirm.add(uid)
                if uid not in favorites.blocked:
                    lots.setdefault(uid,[]).append((analytical,fid,checked))
                    if not analytical:
                        lots.periods[uid] = custom.get(uid,default)*60
    return lots


class Schedule:
    defer_media = False
    def __init__(self):
        self.retry = {}
        self.last_category = {}
        self.turn = self.priority_run = self.retry_run = 0
        self.last_attempt = self.gap = None
        self.failures = {}
        self.streak = self.next_regular = 0
        self.last_regular = None

    def record_attempt(self, now):
        if self.last_attempt is not None:
            elapsed = max(0, now-self.last_attempt)
            self.gap = elapsed if self.gap is None else .85*self.gap+.15*elapsed
        self.last_attempt = now

    def choose(self,lots,now,delay,preview=False):
        fresh,regular,retries,priority = [],[],[],[]
        periods = getattr(lots,"periods",{})
        count = len(lots)
        completed = getattr(lots,'completed',set())
        pending = getattr(lots,'pending',set())
        confirm = getattr(lots,'confirm',set())
        targeted = False
        normal_count = 0
        demand = 0
        longest = 0
        for uid,targets in lots.items():
            favorite = periods.get(uid)
            # A user-defined favorite timer is a separate watch, not a second market check.
            if uid in completed and not favorite:
                continue
            analytical = any(a for a,_,_ in targets)
            period = min(favorite,tracking.INTERVAL) if favorite and analytical else favorite or tracking.INTERVAL
            longest = max(longest,period)
            demand += 1/period
            if not favorite or (analytical and favorite>tracking.INTERVAL):
                normal_count += 1
            if uid in self.retry and self.retry[uid]>now:
                continue
            if favorite:
                due = min((stamp or 0)+favorite for a,_,stamp in targets if not a)
                if due<=now or uid in self.retry:
                    priority.append((self.retry.get(uid,due),uid))
                    continue
            if uid in completed:
                continue
            stamps = [stamp for a,_,stamp in targets if a or not favorite]
            if uid in self.retry:
                retries.append((self.retry[uid]-tracking.INTERVAL,uid))
            elif uid in pending and (None in stamps or
                    (stamps and min(stamps)+(300 if uid in confirm else tracking.INTERVAL)<=now)):
                targeted = True
                fresh.append(uid)
            elif None in stamps:
                fresh.append(uid)
            elif stamps and min(stamps)+tracking.INTERVAL<=now:
                regular.append((min(stamps),uid))
        interval = max(delay,tracking.INTERVAL/max(normal_count,1))
        traffic.queue.update(count=count,waiting=len(priority)+len(fresh)+len(regular)+len(retries)+sum(
            t>now for uid,t in self.retry.items() if uid in lots),
            interval=round(max(delay,self.gap or 0,1/demand if demand else 0),2),
            cycle=round(max(longest,count*max(delay,self.gap or 0))))
        self.next_regular = self.last_regular+interval if self.last_regular is not None else 0
        if preview:
            return None
        due_regular = regular and now>=self.next_regular
        # Give each special queue at most one contested turn in ten.
        self.priority_run = max(0,self.priority_run-1)
        self.retry_run = max(0,self.retry_run-1)
        if priority and (not self.priority_run or not (fresh or retries or due_regular)):
            self.priority_run = 10
            return min(priority)[1]
        if retries and (not self.retry_run or not (fresh or due_regular)):
            self.retry_run = 10
            return min(retries)[1]
        # Reserve one regular turn in five when the current sweep has work.
        if fresh and (self.streak < (4 if targeted else 2) or not due_regular):
            self.streak += 1
            categories = getattr(lots,'categories',{})
            if not categories:
                return next((uid for uid in fresh if uid in pending),fresh[0])
            # Keep one fair round-robin turn in five even when coverage differs widely.
            weighted = self.turn%5 != 4
            coverage = getattr(lots,'coverage',{})
            def order(uid):
                fid = lots[uid][0][1]
                category = categories.get(fid,'')
                return (bool(pending) and uid not in pending,
                        coverage.get(category,1) if weighted else 0,
                        self.last_category.get(category,0),lots[uid][0][2] or 0,fid)
            selected = min(fresh,key=order)
            self.turn += 1
            self.last_category[categories.get(lots[selected][0][1],'')] = self.turn
            return selected
        if due_regular:
            self.streak = 0
            self.last_regular = now
            self.next_regular = now+interval
            return min(regular)[1]
        return None

    async def process(self,client,uid,targets,manual=False):
        if manual:
            traffic.gates["items"].cache.pop("https://www.kufar.by/item/" + uid, None)
        token = traffic.checking.set(True)
        try:
            result = await tracking.fetch(client,uid)
        finally:
            traffic.checking.reset(token)
        status,item = result
        if status=="limited":
            self.retry[uid] = max(time.time()+60,traffic.gates["items"].resume)
            # A rejected request must not consume a full cycle or record an observation.
            self.last_regular = None
            return status
        if status=="error":
            logging.warning("Сверка объявления %s — %s", uid,
                            item.get("reason") or "Нет заголовка или неполные данные Kufar")
            if manual or uid in _pending:
                return ("error", item.get("reason", "Kufar не вернул данные объявления"))
            failures = self.failures[uid] = min(6,self.failures.get(uid,0)+1)
            base = 60 if any(not a for a,_,_ in targets) else 300
            self.retry[uid] = time.time() + min(1800,base*2**(failures-1))
        else:
            self.failures.pop(uid,None)
            self.retry.pop(uid,None)
        written = False
        for analytical,fid,_ in targets:
            connect,active = (market.connect,market.active) if analytical else (favorites.connect,None)
            if analytical and manual:
                active = retained
            saved = await tracking.check(client,fid,connect,active,result=result,expected_uid=uid,
                                         defer_media=analytical and not manual and self.defer_media)
            written = written or saved
        return status if written else "gone"


async def monitor():
    global _wake
    _wake = asyncio.Event()
    import bulk_check
    workers = []
    if bulk_check.enabled:
        import sweep_pages
        workers = [asyncio.create_task(fn()) for fn in (bulk_check.gallery_worker, sweep_pages.worker)]
    try:
        await run_queue(_wake)
    finally:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers,return_exceptions=True)
        _wake = None
        for uid in list(_pending):
            finish(uid, "failed")


async def run_queue(wake):
    global _retry_times
    schedule = Schedule()
    import bulk_check
    schedule.defer_media = bulk_check.enabled
    ready = False
    next_cycle_check = 0
    async with httpx.AsyncClient(timeout=15,follow_redirects=True,max_redirects=4) as client:
        while True:
            uid = None
            wake.clear()
            try:
                if not ready:
                    await tracking.init()
                    ready = True
                if time.time()>=next_cycle_check:
                    next_cycle_check = time.time()+60
                    import bulk_check
                    await bulk_check.advance()
                gate = traffic.gates["items"]
                # Let the SQLite contexts finish closing before the worker exits.
                scan = asyncio.create_task(inventory())
                try:
                    lots = await asyncio.shield(scan)
                except asyncio.CancelledError:
                    await asyncio.gather(scan,return_exceptions=True)
                    raise
                schedule.retry = {k:v for k,v in schedule.retry.items() if k in lots}
                schedule.failures = {k:v for k,v in schedule.failures.items() if k in lots}
                _retry_times = schedule.retry
                now = time.time()
                if gate.resume>now or _pending:
                    schedule.choose(lots,now,gate.delay,preview=True)
                # Pace.get serializes requests and enforces next under its lock.
                # Waiting for a free slot outside that lock starves us during scans.
                wait = gate.resume-now
                if wait>0:
                    if gate.resume > now:
                        for key in list(_pending):
                            finish(key, "limited")
                    await asyncio.sleep(min(wait,10))
                    continue
                uid = next(iter(_pending), None)
                manual = uid is not None
                if manual:
                    targets = (await inventory(uid)).get(uid)
                    if not targets:
                        finish(uid, "gone")
                        continue
                else:
                    uid = schedule.choose(lots,now,gate.delay)
                if uid is None:
                    until = schedule.next_regular-now
                    try:
                        await asyncio.wait_for(wake.wait(), min(until,5) if until>0 else 3)
                    except asyncio.TimeoutError:
                        pass
                    continue
                if not manual:
                    schedule.record_attempt(time.time())
                status = await schedule.process(client,uid,targets if manual else lots[uid],manual)
                finish(uid, status)
            except Exception:
                if uid is not None:
                    if not manual:
                        schedule.retry[uid] = time.time()+300
                    finish(uid, "failed")
                logging.exception("Ошибка очереди проверки объявлений")
                await asyncio.sleep(10)
