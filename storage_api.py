import asyncio
import logging
import os
import socket
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

import locations
import market_archive
import storage
from config import Settings

def apply(core):
    import resale
    paths = storage.roots(locations.BASE/"Archive")
    core.market.PATH = paths["market"]/"market.sqlite3"
    core.favorites.PATH = paths["favorites"]/"favorites.sqlite3"
    core.LAYOUT_PATH = resale.LAYOUT = paths["filters"]/"data/sidebar.json"

@contextmanager
def pause_log():
    handlers = [h for h in logging.getLogger().handlers if isinstance(h,logging.FileHandler)
                and Path(h.baseFilename) == locations.log()]
    def pause(record):
        return False
    try:
        for h in handlers:
            h.addFilter(pause)
            h.acquire()
            try:
                if h.stream:
                    h.stream.close()
                    h.stream = None
            finally:
                h.release()
        yield
    finally:
        for h in handlers:
            h.baseFilename = str(locations.log())
            h.removeFilter(pause)

import lot_queue

def monitors(core):
    return [asyncio.create_task(fn()) for fn in
            (lot_queue.monitor, market_archive.worker, __import__("photo_ocr").worker)]

async def cancel(tasks):
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

@asynccontextmanager
async def paused(core):
    active = [p for p,w in core.workers.items() if w["task"] and not w["task"].done()]
    async with market_archive.lock:
        for p in active:
            core.workers[p]["stop"].set()
        await cancel(core.background)
        try:
            await asyncio.gather(*(core.workers[p]["task"] for p in active),return_exceptions=True)
            yield
        finally:
            apply(core)
            core.background[:] = monitors(core)
            for p in active:
                core.search_session.launch(core,p)

async def snapshot(core):
    async with core.market.connect() as db:
        opts = await market_archive.settings(db)
        folders = [r[0] for r in await db.execute_fetchall("SELECT folder FROM archive_dirs")]
    return storage.roots(opts.path), folders, locations.history(Settings().database_path).resolve()

def transfer(old, paths, folders, history, status):
    import traffic
    # A cancelled asyncio task may still have a database operation in a worker thread.
    with traffic.scan_lock, pause_log():
        storage.move(old, paths, folders, history, status)

def install(core):
    app = core.app
    app.state.storage_ports = (18767,18766)
    status = dict(busy=False)
    requests = set()

    @app.middleware("http")
    async def guard(request, call_next):
        if request.url.path == "/api/storage/progress":
            return await call_next(request)
        if status["busy"]:
            return JSONResponse({"detail":"Идёт перенос данных"},status_code=503)
        marker = asyncio.Event()
        requests.add(marker)
        request.state.marker = marker
        try:
            return await call_next(request)
        finally:
            requests.discard(marker)
            marker.set()

    @app.get("/api/storage/progress")
    async def progress():
        return status.copy()

    @app.get("/api/storage")
    async def read():
        return await asyncio.to_thread(storage.usage, *await snapshot(core))

    def authorize(request):
        if request.headers.get("X-Kufar-Archive") != "1":
            raise HTTPException(403,"Откройте настройки приложения")

    @app.post("/api/storage/open")
    async def show(request: Request, data: dict[str,str]):
        authorize(request)
        try:
            folder = storage.local(data.get("path",""))
            if not folder.is_dir():
                raise ValueError("Папка пока не создана")
            os.startfile(str(folder))
        except (ValueError,OSError) as exc:
            raise HTTPException(400,str(exc)) from exc
        return {"ok":True}

    async def migrate(pending, paths):
        try:
            await asyncio.gather(*(m.wait() for m in pending))
            async with paused(core):
                old, folders, history = await snapshot(core)
                await asyncio.to_thread(transfer,old,paths,folders,history,status)
        except Exception as exc:
            status.update(error=str(exc) or "Не удалось перенести данные")
        finally:
            status.update(busy=False)

    @app.put("/api/storage")
    async def save(request: Request, paths: dict[str,str]):
        authorize(request)
        if status["busy"]:
            raise HTTPException(409,"Уже идёт перенос")
        if not hasattr(core,"background"):
            raise HTTPException(503,"Запустите приложение")
        for port in app.state.storage_ports:
            if request.scope.get("server", ("",0))[1] == port:
                continue
            with socket.socket() as sock:
                sock.settimeout(.2)
                if sock.connect_ex(("127.0.0.1",port)) == 0:
                    raise HTTPException(409,"Перед переносом закройте второй экземпляр Kufar Monitor")
        status.clear()
        status.update(busy=True, stage="Остановка записи")
        app.state.migration = asyncio.create_task(migrate(requests-{request.state.marker},paths))
        return {"ok":True}
