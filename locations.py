"""Persistent storage roots, independent of the launcher's working directory."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
MANIFEST = BASE / "data" / "storage_paths.json"

def read():
    if MANIFEST.exists():
        return {key: Path(value) for key, value in json.loads(MANIFEST.read_text("utf8")).items()}
    return {}

roots = read()

def filters(name):
    return roots.get("filters", Path(".")) / name

def log():
    return roots.get("logs", BASE) / "parser.log"

def history(default):
    return filters("data/kufar.sqlite3") if "filters" in roots else Path(default)
