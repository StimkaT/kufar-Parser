"""Persist running searches and the next check independently of the UI."""
import asyncio
import logging
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from publication_period import bounds


def path(core):
    return core.LAYOUT_PATH.with_name("search_session.sqlite3")


@contextmanager
def database(core):
    file = path(core)
    file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS active(
            profile TEXT PRIMARY KEY, started TEXT NOT NULL, due REAL, cleared TEXT)""")
        yield db


def remember(core, profile):
    state = core.states[profile]
    with database(core) as db:
        db.execute("INSERT OR REPLACE INTO active VALUES(?,?,?,?)",
                   (profile,state["started_at"],state.get("next_check"),state.get("reset_at")))


def forget(core, profile):
    if path(core).exists():
        with database(core) as db:
            db.execute("DELETE FROM active WHERE profile=?", (profile,))


def scheduled(core, profile):
    state = core.states[profile]
    with database(core) as db:
        db.execute("UPDATE active SET due=?,cleared=? WHERE profile=?",
                   (state.get("next_check"),state.get("reset_at"),profile))


def launch(core, profile, deadline=None):
    state = core.states[profile]
    event = asyncio.Event()

    def schedule():
        try:
            scheduled(core,profile)
        except (sqlite3.Error,OSError):
            logging.exception("Не удалось сохранить таймер поиска %s",profile)

    async def worker():
        try:
            wait = (state.get("next_check") or 0) - time.time()
            if wait > 0:
                try:
                    await asyncio.wait_for(event.wait(),timeout=wait)
                except asyncio.TimeoutError:
                    pass
            if event.is_set():
                return
            if deadline is None or time.time() < deadline:
                await core.run(event,state,profile,on_lots=core.record_new_ads,
                               on_batch=core.unread.record,on_schedule=schedule,feed_store=core.unread)
            # A finite search ended on its own. Closing and moving storage set the event.
            if not event.is_set():
                forget(core,profile)
        except Exception:
            state["error"] = "Поиск прерван. Проверьте настройки и журнал"
            logging.exception("Ошибка поиска %s",profile)
        finally:
            state.update(running=False,next_check=None)

    state["running"] = True
    core.workers[profile].update(stop=event,task=asyncio.create_task(worker()))


def restore(core):
    if not path(core).exists():
        return
    with database(core) as db:
        rows = db.execute("SELECT profile,started,due,cleared FROM active ORDER BY due,profile").fetchall()
    if not rows:
        return
    queries = {q.get("profile"):q for q in core.load_config().get("queries",[])}
    now = datetime.now(timezone.utc)
    slot = now.timestamp()
    for profile,started,due,cleared in rows:
        if profile == "test" or profile not in queries:
            forget(core, profile)
            continue
        try:
            original = datetime.fromisoformat(started)
            if original.tzinfo is None:
                raise ValueError()
            _, end = bounds(queries[profile].get("period",{}),original)
            if end and end <= now:
                forget(core, profile)
                continue
            next_check = max(slot,float(due or 0))
        except (TypeError, ValueError, OverflowError):
            logging.warning("Некорректный период поиска %s",profile)
            forget(core,profile)
            continue
        core.ensure_profile(profile)
        task = core.workers[profile]["task"]
        if task is not None and not task.done():
            continue
        deadline = end.timestamp() if end else None
        if deadline:
            next_check = min(next_check,deadline)
        core.states[profile].update(started_at=started,reset_at=cleared,
                                    next_check=next_check,error="",progress=None)
        launch(core,profile,deadline)
        slot = max(slot,next_check+1)
