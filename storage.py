"""Move only Kufar-owned files. The manifest is the single commit point."""
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
import locations

FILES = {"market": ["market.sqlite3"], "favorites": ["favorites.sqlite3"],
         "filters": ["config.yaml", "data/sidebar.json", "data/search_session.sqlite3", "data/kufar.sqlite3"],
         "comments": ["comments.sqlite3"], "logs": ["parser.log"], "traffic": ["traffic.sqlite3"]}
CARDS = {"Объявление.json", "Описание.txt", "Характеристики.json", "Характеристики.txt", "История цен.csv"}

def roots(archive):
    base = locations.BASE
    return dict(archive=Path(archive), market=base/"data", favorites=base/"data",
                comments=base/"data", filters=base, logs=base, traffic=base/"data") | locations.roots

def local(value):
    path = Path(str(value).strip())
    if (not path.is_absolute() or not path.name or ".." in path.parts
            or str(path).startswith(chr(92)*2) or ":" in str(path)[len(path.anchor):]):
        raise ValueError("Укажите полный путь к локальной папке")
    return path.resolve()

def check_link(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Вместо ссылки нужна обычная папка или файл: {path}")
    return path

def owned(root, key, folders, history=None):
    if key != "archive":
        for name in FILES[key]:
            src = root/name
            if history and name == "data/kufar.sqlite3":
                src = history
            if src.parent.resolve() != src.parent:
                raise ValueError(f"Вложенная папка перенаправлена: {src.parent}")
            if check_link(src).exists():
                yield src, Path(name)
        return
    for name in folders:
        if Path(name).name != name or name in ("", ".", ".."):
            raise ValueError("Некорректное имя фильтра")
        group = check_link(root/name)
        if not group.exists():
            continue
        for ad in group.iterdir():
            if not ad.name.isdecimal() or not check_link(ad).is_dir():
                continue
            if not check_link(ad/"Объявление.json").is_file():
                continue
            for src in ad.iterdir():
                if src.name in CARDS and check_link(src).is_file():
                    yield src, src.relative_to(root)
                if src.name == "Фото" and check_link(src).is_dir():
                    for photo in src.iterdir():
                        if (photo.stem.isdecimal() and photo.suffix.lower() in
                                (".jpg",".webp",".avif",".png",".gif") and check_link(photo).is_file()):
                            yield photo, photo.relative_to(root)

def usage(paths, folders, history):
    result = {}
    for key, root in paths.items():
        try:
            parent = next(p for p in (root, *root.parents) if p.exists())
            free = shutil.disk_usage(parent).free
            size = sum(p.stat().st_size for p,_ in owned(root,key,folders,history))
        except (OSError,ValueError,StopIteration):
            free = size = None
        result[key] = dict(path=str(root), used=size, free=free)
    return result

def database(path, flush=False):
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)) as db:
        if flush and db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise ValueError(f"База занята: {path}")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError(f"Ошибка проверки базы: {path}")

def persist(paths):
    manifest = locations.MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=manifest.parent,delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(json.dumps(paths,default=str,ensure_ascii=False).encode())
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(manifest)
    finally:
        tmp.unlink(missing_ok=True)
    locations.roots = paths

def move(old, requested, folders, history, status):
    if old.keys() != requested.keys():
        raise ValueError("Получены не все пути")
    new = {k:local(v) for k,v in requested.items()}
    if new["filters"] != old["filters"] and not (old["filters"]/"config.yaml").is_file():
        raise ValueError("Исходный файл настроек фильтров недоступен")
    plan, required = [], {}
    status.update(stage="Проверка папок", total=0, done=0, ads=0, photos=0, cards=0, images=0)
    for key, root in new.items():
        source = old[key].resolve()
        if source == root:
            continue
        if key == "archive" and (root.is_relative_to(source) or source.is_relative_to(root)):
            raise ValueError("Выберите отдельную папку вне старого архива")
        if not source.is_dir() and (key != "archive" or folders):
            raise ValueError(f"Исходная папка недоступна: {source}")
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root):
            pass
        if key != "archive":
            for name in FILES[key]:
                target = root/name
                if target.resolve() != target or target.exists():
                    raise ValueError(f"Путь уже занят: {target}")
                if target.suffix == ".sqlite3" and any(Path(str(target)+s).exists() for s in ("-wal","-shm","-journal")):
                    raise ValueError(f"Остались служебные файлы базы: {target}")
        else:
            for name in folders:
                if Path(name).name != name or check_link(root/name).exists():
                    raise ValueError(f"Папка фильтра уже существует: {name}")
        for src, name in owned(source,key,folders,history):
            dest = root/name
            if dest.exists() or dest.resolve() != dest:
                raise ValueError(f"Путь занят: {dest}")
            if src.suffix == ".sqlite3":
                database(src, True)
            size = src.stat().st_size
            volume = root.stat().st_dev
            required[volume] = required.get(volume,0)+size
            if required[volume] > shutil.disk_usage(root).free:
                raise ValueError(f"Недостаточно места: {root}")
            status["total"] += size
            status["ads"] += int(src.name=="Объявление.json")
            status["photos"] += int(src.parent.name=="Фото")
            plan.append((src,dest,source if key=="archive" else None))
    created = []
    try:
        for src,dest,_ in plan:
            dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.resolve() != dest:
                raise ValueError(f"Путь изменился: {dest}")
            status["stage"] = "Перенос данных"
            with src.open("rb") as inp, dest.open("xb") as out:
                created.append(dest)
                while block := inp.read(1024*1024):
                    out.write(block)
                    status["done"] += len(block)
                out.flush()
                os.fsync(out.fileno())
            status["stage"] = "Проверка данных"
            with src.open("rb") as inp, dest.open("rb") as out:
                while True:
                    block = inp.read(1024*1024)
                    if block != out.read(1024*1024):
                        raise ValueError(f"Ошибка проверки: {dest}")
                    if not block:
                        break
            if src.suffix == ".sqlite3":
                database(dest)
            status["cards"] += int(src.name=="Объявление.json")
            status["images"] += int(src.parent.name=="Фото")
        persist(locations.roots | {k:v for k,v in new.items() if old[k].resolve()!=v})
    except BaseException:
        for dest in reversed(created):
            try:
                dest.unlink(missing_ok=True)
                clean_empty(dest, new["archive"])
            except OSError:
                pass
        raise
    status["stage"] = "Завершение переноса"
    remaining = 0
    for src,_,root in plan:
        try:
            src.unlink()
            if root:
                clean_empty(src,root)
        except OSError:
            remaining += 1
    if remaining:
        status["warning"] = f"Перенос завершён. Не удалось удалить старые копии: {remaining}"

def clean_empty(file, root):
    for parent in file.parents:
        if parent == root or not parent.is_relative_to(root):
            break
        try:
            parent.rmdir()
        except OSError:
            break
