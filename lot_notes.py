"""Private lot comments and attachments stored in the user's local data directory."""
import asyncio
import subprocess
import uuid
import aiosqlite
from fastapi import APIRouter, HTTPException, Request, Response
import favorites
import locations

router = APIRouter(prefix="/api/notes")


def database():
    folder = locations.roots.get("comments", locations.BASE / "data")
    folder.mkdir(parents=True, exist_ok=True)
    return aiosqlite.connect(folder / "comments.sqlite3")


async def require_like(uid):
    async with favorites.connect() as db:
        if not await db.execute_fetchall("""SELECT 1 FROM favorites WHERE ad_id=?
                AND ad_id NOT IN (SELECT ad_id FROM negative)""", (uid,)):
            raise HTTPException(403, "Комментарий доступен только в избранном")


async def init(db):
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS notes(uid TEXT PRIMARY KEY, body TEXT, revision TEXT);
        CREATE TABLE IF NOT EXISTS media(key TEXT PRIMARY KEY, uid TEXT, mime TEXT, data BLOB);
        CREATE INDEX IF NOT EXISTS media_uid ON media(uid);
    """)


def mp3(data):
    import imageio_ffmpeg
    try:
        job = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
            "-protocol_whitelist", "pipe", "-f", "webm", "-i", "pipe:0", "-map", "0:a:0",
            "-ac", "1", "-ar", "44100", "-b:a", "96k", "-f", "mp3", "pipe:1"],
            input=data, capture_output=True, timeout=60, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if len(job.stdout) > 256:
            return job.stdout
    except (OSError, RuntimeError, subprocess.SubprocessError):
        pass
    raise HTTPException(422, "Не удалось преобразовать запись в MP3")


@router.get("/{uid}")
async def load(uid: str):
    await require_like(uid)
    async with database() as db:
        await init(db)
        await db.execute("BEGIN")
        rows = await db.execute_fetchall("SELECT body,revision FROM notes WHERE uid=?", (uid,))
        files = await db.execute_fetchall("SELECT key,mime FROM media WHERE uid=? ORDER BY rowid", (uid,))
    body, rev = rows[0] if rows else ("", "")
    return dict(body=body, revision=rev, files=[dict(key=k,mime=m) for k,m in files])


@router.get("/{uid}/{key}")
async def attachment(uid: str, key: str):
    await require_like(uid)
    async with database() as db:
        await init(db)
        rows = await db.execute_fetchall("SELECT data,mime FROM media WHERE uid=? AND key=?", (uid,key))
    if not rows:
        raise HTTPException(404)
    return Response(rows[0][0], media_type=rows[0][1],
                    headers={"X-Content-Type-Options":"nosniff","Cache-Control":"no-store"})


@router.post("/{uid}")
async def save(uid: str, request: Request):
    if request.headers.get("X-Kufar-Note") != "1":
        raise HTTPException(403)
    await require_like(uid)
    if int(request.headers.get("content-length") or 0) > 65000000:
        raise HTTPException(413, "Сохраняйте вложения порциями до 60 МБ")
    new = []
    async with request.form(max_files=30, max_fields=500) as form:
        body = form.get("body", "")
        keep = set(form.getlist("keep"))
        revision = form.get("revision", "")
        for kind, file in form.multi_items():
            if kind not in ("photo","voice"):
                continue
            data = await file.read(20000001)
            if len(data) > 20000000:
                raise HTTPException(413, "Один файл не должен превышать 20 МБ")
            if kind == "voice":
                data = await asyncio.to_thread(mp3, data)
                mime = "audio/mpeg"
            elif data.startswith(bytes.fromhex("ffd8ff")):
                mime = "image/jpeg"
            elif data.startswith(bytes.fromhex("89504e470d0a1a0a")):
                mime = "image/png"
            elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                mime = "image/webp"
            else:
                raise HTTPException(422, "Выберите фото JPEG, PNG или WebP")
            new.append((uuid.uuid4().hex,uid,mime,data))
    await require_like(uid)
    async with database() as db:
        await init(db)
        await db.execute("BEGIN IMMEDIATE")
        old = await db.execute_fetchall("SELECT revision FROM notes WHERE uid=?", (uid,))
        if revision != (old[0][0] if old else ""):
            raise HTTPException(409, "Комментарий изменился. Откройте его заново")
        keys = await db.execute_fetchall("SELECT key FROM media WHERE uid=?", (uid,))
        await db.executemany("DELETE FROM media WHERE key=?", [(k,) for k, in keys if k not in keep])
        await db.executemany("INSERT INTO media VALUES(?,?,?,?)", new)
        await db.execute("INSERT OR REPLACE INTO notes VALUES(?,?,?)", (uid,body,uuid.uuid4().hex))
        await db.commit()
    return {"ok": True}
