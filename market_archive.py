"""File copies for analytics. SQLite remains the source of truth."""
import asyncio
import csv
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import market
from config import load_config

router = APIRouter(prefix="/api/archive")
lock = asyncio.Lock()
last_error = ""
MINSK = timezone(timedelta(hours=3))


class Options(BaseModel):
    path: str
    photos: bool = True
    description: bool = True
    history: bool = True
    specs: bool = True


async def init(db):
    await db.executescript("""
    CREATE TABLE IF NOT EXISTS archive_config(id INTEGER PRIMARY KEY, options TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS archive_queue(profile TEXT, fid INTEGER, ticket TEXT,
        PRIMARY KEY(profile,fid), FOREIGN KEY(profile,fid) REFERENCES membership(profile,fid) ON DELETE CASCADE);
    CREATE TABLE IF NOT EXISTS archive_dirs(profile TEXT PRIMARY KEY, folder TEXT NOT NULL);
    CREATE TRIGGER IF NOT EXISTS export_new AFTER INSERT ON membership BEGIN
        INSERT INTO archive_queue VALUES(NEW.profile,NEW.fid,hex(randomblob(12)))
        ON CONFLICT(profile,fid) DO UPDATE SET ticket=excluded.ticket;
    END;
    CREATE TRIGGER IF NOT EXISTS export_change AFTER UPDATE OF disposition ON membership BEGIN
        INSERT INTO archive_queue VALUES(NEW.profile,NEW.fid,hex(randomblob(12)))
        ON CONFLICT(profile,fid) DO UPDATE SET ticket=excluded.ticket;
    END;
    """)
    for table, event in (("watches","INSERT"),("gallery","UPDATE OF photo")):
        await db.execute(f"""CREATE TRIGGER IF NOT EXISTS export_{table} AFTER {event} ON {table} BEGIN
            INSERT INTO archive_queue SELECT profile,fid,hex(randomblob(12)) FROM membership
            WHERE fid=NEW.fid AND disposition=0
            ON CONFLICT(profile,fid) DO UPDATE SET ticket=excluded.ticket;
        END""")
    default = Options(path=str(market.PATH.parent.parent / "Archive"))
    cursor = await db.execute("INSERT OR IGNORE INTO archive_config VALUES(1,?)",(default.model_dump_json(),))
    if cursor.rowcount:
        await queue_all(db)
    await db.commit()


async def queue_all(db):
    await db.execute("""INSERT OR REPLACE INTO archive_queue
        SELECT profile,fid,hex(randomblob(12)) FROM membership""")


async def settings(db):
    opts = Options.model_validate_json((await db.execute_fetchall("SELECT options FROM archive_config WHERE id=1"))[0][0])
    import locations
    if "archive" in locations.roots:
        opts.path = str(locations.roots["archive"])
    return opts


def validate(path):
    root = Path(path.strip())
    if not root.is_absolute() or not root.name or ".." in root.parts or str(root).startswith("\\\\"):
        raise ValueError("Укажите полный путь к локальной папке, например F:/KufarArchive")
    root.mkdir(exist_ok=True,parents=True)
    root = root.resolve()
    with tempfile.NamedTemporaryFile(dir=root):
        pass
    return root


def size(root):
    parent = root
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    used = sum(p.stat().st_size for p in root.glob("* [[]mkt_*[]]/*/**/*") if p.is_file())
    return used, shutil.disk_usage(parent).free


def atomic(path, content):
    temp = path.with_name("."+uuid.uuid4().hex+".tmp")
    try:
        temp.write_bytes(content)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def formatted(stamp):
    return datetime.fromtimestamp(stamp,MINSK).strftime("%d.%m.%Y %H:%M:%S") if stamp else ""


def lot_path(opts, folder, uid):
    root = Path(opts.path).resolve()
    target = root / folder / str(uid)
    if (not str(uid).isascii() or not str(uid).isdecimal() or not folder
            or Path(folder).name != folder or folder in (".","..")
            or target.resolve() != target or not target.is_relative_to(root)):
        raise ValueError("Недопустимый путь лота")
    return target


def save_specs(target, params):
    if not params:
        return
    text = chr(10).join(f"{key}: {value}" for key,value in params)
    atomic(target/"Характеристики.json",json.dumps(params,ensure_ascii=False,indent=2).encode("utf-8"))
    atomic(target/"Характеристики.txt",(text+chr(10)).encode("utf-8-sig"))


@router.post("/open/{profile}/{uid}")
async def open_lot(profile: str, uid: str, request: Request):
    if request.headers.get("X-Kufar-Archive") != "1":
        raise HTTPException(403,"Откройте карточку объявления")
    async with lock, market.connect() as db:
        rows = await db.execute_fetchall("""SELECT m.fid FROM membership m
            JOIN favorites f ON m.fid=f.id WHERE m.profile=? AND f.ad_id=? AND m.disposition!=2""",
            (profile,uid))
        if not rows:
            raise HTTPException(404,"Объявление не найдено в этом фильтре")
        opts = await settings(db)
        async def directory():
            dirs = await db.execute_fetchall("SELECT folder FROM archive_dirs WHERE profile=?", (profile,))
            return lot_path(opts,dirs[0][0],uid) if dirs else None
        try:
            target = await directory()
            if target is None or not target.is_dir():
                names = {q["profile"]:q["name"] for q in load_config()["queries"]}
                await export_one(db,opts,profile,rows[0][0],None,names)
                target = await directory()
            if target is None or not target.is_dir():
                raise HTTPException(404,"Папка объявления недоступна")
            await asyncio.to_thread(os.startfile,str(target))
        except (ValueError,OSError) as exc:
            raise HTTPException(400,"Не удалось открыть папку. Проверьте путь архива и права доступа.") from exc
    return {"ok":True}


def save_files(opts, folder, card, summary, details, events, photos, disposition):
    root = Path(opts.path).resolve()
    target = lot_path(opts,folder,card["ad_id"])
    target.mkdir(parents=True,exist_ok=True)
    def write(name, text):
        atomic(target/name, text.encode("utf-8-sig" if name.endswith(".csv") else "utf-8"))

    body = details.get("description") or card.get("description") or ""
    public = {k:v for k,v in card.items() if k not in ("description","market")}
    public.update(title=details.get("title") or card.get("subject"), status=summary.get("known","active"),
                  tracked=["отслеживается","исключено","очищено","в корзине"][disposition],
                  last_price_byn=summary.get("price",card.get("price_byn")),
                  published_minsk=formatted(card["published_ts"]), checked_minsk=formatted(summary.get("checked")))
    write("Объявление.json",json.dumps(public,ensure_ascii=False,indent=2))
    if opts.description:
        write("Описание.txt",body)
    if opts.specs:
        save_specs(target, details.get("params"))
    if opts.history:
        out = io.StringIO(newline="")
        writer = csv.writer(out,delimiter=";")
        writer.writerow(["Время (Минск)","Цена BYN","Статус"])
        writer.writerow([formatted(card["saved_at"]),card.get("price_byn"),"Начало наблюдения"])
        for stamp, value, status in events:
            writer.writerow([formatted(stamp),value,status])
        write("История цен.csv",out.getvalue())
    if opts.photos and photos:
        images = target / "Фото"
        if not images.resolve().is_relative_to(root):
            raise ValueError("Недопустимый путь фотографий")
        images.mkdir(exist_ok=True)
        for i,(mime,data) in enumerate(photos,1):
            if not data:
                continue
            ext = {"image/jpeg":"jpg","image/png":"png","image/webp":"webp","image/gif":"gif","image/avif":"avif"}[mime]
            dest = images / f"{i:02}.{ext}"
            if not dest.exists() or dest.stat().st_size != len(data):
                atomic(dest,data)


async def export_one(db, opts, profile, fid, ticket, names):
    rows = await db.execute_fetchall("""SELECT snapshot,summary,details,disposition FROM favorites f
        JOIN membership m ON f.id=m.fid LEFT JOIN watches w ON f.id=w.fid
        WHERE m.profile=? AND m.fid=?""",(profile,fid))
    if not rows:
        return
    raw, summary, details, disposition = rows[0]
    dirs = await db.execute_fetchall("SELECT folder FROM archive_dirs WHERE profile=?", (profile,))
    if dirs:
        folder = dirs[0][0]
    else:
        name = re.sub(r'[<>:"/|?*\x00-\x1f]', "_", names.get(profile,"Фильтр").replace(chr(92),"_"))[:64].strip(" .")
        folder = (name or "Фильтр")+" ["+re.sub("[^A-Za-z0-9_-]","_",profile)+"]"
        await db.execute("INSERT OR IGNORE INTO archive_dirs VALUES(?,?)",(profile,folder))
        await db.commit()
    events = await db.execute_fetchall("SELECT stamp,price,status FROM observations WHERE fid=? ORDER BY id",(fid,)) if opts.history else []
    photos = await db.execute_fetchall("""SELECT mime,photo FROM gallery
        WHERE fid=? AND photo IS NOT NULL ORDER BY id""",(fid,)) if opts.photos else []
    await asyncio.to_thread(save_files,opts,folder,json.loads(raw),json.loads(summary or "{}"),
                            json.loads(details or "{}"),events,photos,disposition)
    await db.execute("DELETE FROM archive_queue WHERE profile=? AND fid=? AND ticket=?",(profile,fid,ticket))
    await db.commit()


async def batch():
    global last_error
    async with lock, market.connect() as db:
        rows = await db.execute_fetchall("SELECT profile,fid,ticket FROM archive_queue ORDER BY rowid LIMIT 8")
        if not rows:
            return False
        opts = await settings(db)
        names = {q["profile"]:q["name"] for q in (await asyncio.to_thread(load_config))["queries"]}
        for row in rows:
            await export_one(db,opts,*row,names)
        last_error = ""
        return True


async def worker():
    global last_error
    import market_retention
    import time
    next_cleanup = 0
    while True:
        try:
            if time.monotonic() >= next_cleanup:
                next_cleanup = time.monotonic() + 60
                await market_retention.maintain()
                import market_media
                await market_media.sweep()
            more = await batch()
            await asyncio.sleep(.1 if more else 5)
        except Exception as exc:
            last_error = "Выгрузка приостановлена. Проверьте путь, место и права записи. "+str(exc)
            logging.exception("Ошибка файлового архива")
            await asyncio.sleep(20)


@router.get("")
async def info():
    async with market.connect() as db:
        opts = await settings(db)
        pending = (await db.execute_fetchall("SELECT count(*) FROM archive_queue"))[0][0]
    try:
        used, free = await asyncio.to_thread(size,Path(opts.path))
    except OSError:
        used, free = None, None
    return dict(options=opts, used=used,free=free,pending=pending,error=last_error)


@router.put("")
async def update_options(opts: Options, export: bool=False):
    async with market.connect() as db:
        if Path(opts.path) != Path((await settings(db)).path):
            raise HTTPException(409, "Измените путь через общие настройки")
    return await save(opts, export)
async def save(opts: Options, export: bool=False):
    global last_error
    try:
        opts.path = str(await asyncio.to_thread(validate,opts.path))
    except (OSError,ValueError) as exc:
        raise HTTPException(400,"Папка недоступна для записи. "+str(exc)) from exc
    async with lock, market.connect() as db:
        previous = await settings(db)
        export = export or (opts.specs and not previous.specs)
        await db.execute("UPDATE archive_config SET options=? WHERE id=1",(opts.model_dump_json(),))
        if export:
            await queue_all(db)
        await db.commit()
        last_error = ""
    return {"ok":True}


def pick():
    code = """import tkinter as tk
from tkinter import filedialog
import sys
window=tk.Tk()
window.withdraw()
window.attributes('-topmost',True)
folder=filedialog.askdirectory(parent=window,title='Папка Kufar Monitor')
window.destroy()
sys.stdout.buffer.write(folder.encode('utf-8'))"""
    result = subprocess.run([sys.executable,"-c",code],capture_output=True,timeout=180,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
    return result.stdout.decode("utf-8")


@router.post("/browse")
async def browse(request: Request):
    if request.headers.get("X-Kufar-Archive") != "1":
        raise HTTPException(403,"Откройте настройки приложения")
    try:
        return dict(path=await asyncio.to_thread(pick))
    except (OSError,subprocess.SubprocessError) as exc:
        raise HTTPException(400,"Не удалось открыть выбор папки. Введите путь вручную.") from exc
