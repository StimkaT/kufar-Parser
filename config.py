from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
import yaml

class Settings(BaseSettings):
    telegram_token: str = ""
    telegram_chat_id: str = ""
    openai_api_key: str = ""
    openai_base_url: str | None = None
    openai_model: str = "gpt-4o-mini"
    proxy_url: str | None = None
    kufar_email: str = ""
    kufar_password: str = ""
    database_path: str = "data/kufar.sqlite3"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

import locations

def load_config(path=None):
    if path is None:
        path = locations.filters("config.yaml")
    with open(path, encoding="utf-8") as file:
        data = yaml.safe_load(file)
    import resale_zone
    for q in (data or {}).get('queries',[]):
        resale_zone.normalize(q)
    return data

def save_config(data, path=None):
    if path is None:
        path = locations.filters("config.yaml")
    from uuid import uuid4
    path = Path(path)
    temp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        temp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

