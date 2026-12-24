import asyncio
import search_session
import favorites
import lot_notes
import lot_tracking
import market
import unread
import resale_zone as zone
import market_archive
import market_retention as retention
import json
import re
import uuid
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field, model_validator
from datetime import datetime, timezone
from collections import deque
from time import time_ns
from main import run, parse_timestamp
from config import Settings, load_config, save_config
from kufar_messaging import KufarMessaging

states = {}
# Keep separate batches when several checks finish between browser polls.
speech_events = deque(maxlen=512)


def speech_cursor():
    last = speech_events[-1]["id"] if speech_events else 0
    return max(time_ns() // 1000, last + 1)


def record_new_ads(profile, name, count, ids=None):
    if profile and profile != "test" and count > 0:
        speech_events.append({"id": speech_cursor(), "profile": profile,
                              "name": name, "count": count})
        if ids is not None:
            speech_events[-1]["lots"] = set(map(str, ids))


def announcements(after):
    for event in speech_events:
        if event["id"] > after:
            item = event.copy()
            ids = item.pop("lots", None)
            if ids is not None:
                item["count"] = len(ids - favorites.blocked)
            if item["count"]:
                yield item


def visible_state(state,profile=''):
    if not favorites.blocked and not zone.applies(profile):
        return state
    ads = [card for card in state["ads"] if favorites.visible(card) and zone.visible(profile,card)]
    return dict(state, ads=ads, found=len(ads))


workers = {}


def filter_timers():
    now = time_ns() / 1e9
    timers = {}
    for key, state in states.items():
        if not state["running"] or key == "test":
            continue
        due = state.get("next_check") or 0
        gate = traffic.gates.get("search" if due else state.get("waiting_api"))
        resume = gate.resume if gate else 0
        if resume > max(now, due):
            timers[key] = {"phase": "limited", "seconds": resume - now}
        elif due > now:
            timers[key] = {"phase": "waiting", "seconds": due - now}
        else:
            timers[key] = {"phase": "checking", "seconds": 0}
            progress = state.get("progress") or {}
            if not due and progress.get("started"):
                timers[key].update(rows=progress["rows"], pages=progress["pages"],
                                   elapsed=max(0, now - progress["started"]))
    return timers

@asynccontextmanager
async def lifespan(app):
    await favorites.read(False)
    await market.init()
    photo_ocr.init()
    await traffic.start()
    import bulk_check
    await bulk_check.start()
    for key, cards in (await unread.restore(all_cards=True)).items():
        ensure_profile(key)
        cards.sort(key=lambda c: parse_timestamp(c["list_time"]).timestamp(), reverse=True)
        states[key].update(ads=cards, found=len(cards))
    global background
    background = storage_api.monitors(sys.modules[__name__])
    valuation_job = asyncio.create_task(radar.autoquote.queue.run())
    radar_job = __import__('asyncio').create_task(radar.maintain())
    catalog_job = asyncio.create_task(radar.catalog_auto.worker(radar.database))
    try:
        search_session.restore(sys.modules[__name__])
        yield
    finally:
        if getattr(app.state, "migration", None):
            await app.state.migration
        await storage_api.cancel(background + [catalog_job,radar_job,valuation_job])
        for worker in workers.values():
            if worker["stop"] is not None:
                worker["stop"].set()
        await asyncio.gather(*(w["task"] for w in workers.values() if w["task"] and not w["task"].done()),
                             return_exceptions=True)

app = FastAPI(title="Kufar Monitor", lifespan=lifespan)
import radar
app.add_middleware(radar.RadarWrites)
app.include_router(radar.router)
app.include_router(favorites.router)
app.include_router(lot_notes.router)
app.include_router(lot_tracking.router)
import lot_queue
app.include_router(lot_queue.router)
app.include_router(market.router)
app.include_router(market_archive.router)
app.include_router(unread.router)
import analytics_reset
app.include_router(analytics_reset.router)
import training_center
app.include_router(training_center.router)
import photo_ocr
app.include_router(photo_ocr.router)

import traffic

@app.get("/api/traffic")
async def traffic_stats(period: str="all"):
    return await traffic.stats(period)


@app.get("/traffic.js")
async def traffic_script():
    return FileResponse(Path(__file__).with_name("traffic.js"),media_type="text/javascript")


@app.put("/api/market/{profile}/excluded/{uid}")
async def set_excluded(profile: str, uid: str, excluded: bool):
    if not profile.startswith("mkt_") or not uid.isdecimal():
        raise HTTPException(400,"Неверный фильтр или объявление")
    await market.exclude(profile,uid,excluded)
    return {"ok":True}

@app.put("/api/market/{profile}/restore/{uid}")
async def restore_market(profile: str, uid: str):
    if not profile.startswith("mkt_") or not uid.isdecimal():
        raise HTTPException(400,"Неверный фильтр или объявление")
    await retention.restore(profile,uid)
    return {"ok":True}

@app.post("/api/market/{profile}/clear")
async def clear_market(profile: str, expected: int):
    if not profile.startswith("mkt_") or expected < 0:
        raise HTTPException(400, "Неверные параметры очистки")
    ensure_profile(profile)
    stamp = await market.clear(profile,expected)
    states[profile].update(found=0, ads=[], error="", reset_at=datetime.fromtimestamp(stamp,timezone.utc).isoformat())
    return {"ok":True}



@app.get("/analytics.js")
async def analytics_script():
    return FileResponse(Path(__file__).with_name("analytics.js"), media_type="text/javascript")
from category_filter import SECTIONS, CODES
CATEGORY_JSON = json.dumps(SECTIONS, ensure_ascii=False)
FIELD_JSON = json.dumps(json.loads(Path(__file__).with_name('kufar_fields.json').read_text(encoding='utf-8')),
                        ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
CODE_JSON = json.dumps(CODES,ensure_ascii=False).replace('<',r'\u003c')
REGION_DATA = json.loads(Path(__file__).with_name("regions.json").read_text(encoding="utf-8"))
REGION_JSON = json.dumps(REGION_DATA, ensure_ascii=False)
TEST_AD = {"ad_id":"1101097247", "subject":"ТЕСТ: отправка сообщения на Kufar", "description":"Тестовый лот для проверки отправки", "price_byn":0, "list_time":"", "area_name":"Тестовое объявление", "ad_link":"https://www.kufar.by/item/1101097247", "image_url":None, "pinned":True}

from publication_period import bounds


class ProfileLimits(BaseModel):
    enabled: bool = True
    minimum: float | None = Field(None,ge=0,allow_inf_nan=False)
    maximum: float | None = Field(None,ge=0,allow_inf_nan=False)
    driven: float | None = Field(None,ge=0,allow_inf_nan=False)
    triggers: list[str] = []
    require_engine: bool = True
    skip_parts: bool = True

    @model_validator(mode='after')
    def check_range(self):
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Проверьте границы диапазона")
        return self


class PurchaseArea(BaseModel):
    regions: dict[str, list[str]]
    circles: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode='after')
    def check_areas(self):
        for region, codes in self.regions.items():
            areas = {str(r.get('area')) for r in REGION_DATA if str(r.get('region')) == region}
            if not areas or not set(codes).issubset(areas):
                raise ValueError("Проверьте регион и город")
        for key, radius in self.circles.items():
            if key not in zone.purchase_centers() or not 0 < radius <= 1000:
                raise ValueError("Проверьте центр и радиус зоны покупки")
        return self


class FilterRequest(BaseModel):
    purchase: PurchaseArea | None = None
    limits: ProfileLimits | None = None
    period: dict = Field(default_factory=dict)
    profile: str | None = None
    name: str
    query_text: str = ""
    text_words: list[str] = []
    exclude_words: list[str] = []
    category_words: list[str] = []
    category: str = ""
    category_params: dict[str, str] = Field(default_factory=dict)
    interval_seconds: int = Field(default=180, ge=10, le=86400)
    section: str = ""
    subcategory: str = ""
    region: str = ""
    area: list[str] = []
    locations: dict[str, list[str]] = Field(default_factory=dict)
    categories: dict[str, list[str]] = Field(default_factory=dict)
    min_price_byn: float | None = Field(None, ge=0, allow_inf_nan=False)
    max_price_byn: float | None = Field(None, ge=0, allow_inf_nan=False)
    only_private: bool = False
    only_non_private: bool = False
    only_free: bool = False
    resale: bool = False
    spec: str = ""

def ensure_profile(profile: str):
    states.setdefault(profile, {"running": False, "last_check": "никогда", "found": 0, "error": "", "ads": [], "started_at": None, "reset_at": None})
    workers.setdefault(profile, {"stop": None, "task": None})

@app.get("/favorites.js")
async def favorites_script():
    return FileResponse(Path(__file__).with_name("favorites.js"), media_type="text/javascript")


class FavoriteSource(BaseModel):
    source: str = Field(default="", max_length=4000)
    negative: bool = False


@app.put("/api/favorites/{uid}")
async def add_favorite(uid: str, request: FavoriteSource):
    if not re.fullmatch(r"[0-9]+", uid):
        raise HTTPException(400, "Неверный номер объявления")
    ad = await favorites.saved_card(uid)
    if ad is not None:
        return await favorites.save(ad, request.source, request.negative)
    ad = TEST_AD if uid == TEST_AD["ad_id"] else next(
        (item for state in states.values() for item in state["ads"]
         if str(item["ad_id"]) == uid), None)
    if ad is None and market.PATH.exists():
        try:
            record = await market.history(uid)
            ad = dict(record["card"], price_byn=record["summary"].get("price", record["card"].get("price_byn")))
            ad.pop("market", None)
        except HTTPException as error:
            if error.status_code != 404:
                raise
    if ad is None:
        raise HTTPException(404, "Объявление уже отсутствует в выдаче")
    return await favorites.save(ad, request.source, request.negative)


@app.get("/api/filters")
async def list_filters():
    queries = load_config().get("queries", [])
    for query in queries:
        ensure_profile(query["profile"])
    from resale import AREAS
    for q in queries:
        if q.get("region") == "minsk_plus" and not q.get("locations"):
            q["locations"] = {"7": [], "5": sorted(AREAS)}
    return queries

@app.get("/api/regions")
async def list_regions():
    return REGION_DATA

@app.post("/api/filters")
async def save_filter(request: FilterRequest):
    try:
        bounds(request.period, datetime.now(timezone.utc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    data = load_config()
    queries = data.setdefault("queries", [])
    profile = request.profile or uuid.uuid4().hex[:10]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", profile):
        raise HTTPException(status_code=400, detail="Некорректный ID фильтра")
    if request.resale and not 60 <= request.interval_seconds <= 300:
        raise HTTPException(400, "Для набора выберите интервал от 60 до 300 секунд")
    if any(not region.isdecimal() or any(not code.isdecimal() for code in codes)
           for region, codes in request.locations.items()):
        raise HTTPException(400, "Проверьте выбранные регионы и города")
    item = request.model_dump(exclude={"profile"})
    item["profile"] = profile
    if request.only_private and request.only_non_private:
        raise HTTPException(400, "Выберите один тип продавца")
    zone.normalize(item)
    item["text_words"] = [word.strip() for word in request.text_words if word.strip()]
    item["exclude_words"] = [word.strip() for word in request.exclude_words if word.strip()]
    item["category_words"] = [word.strip() for word in request.category_words]
    item["area"] = [value.strip() for value in request.area if value.strip()]
    if not item["only_free"] and item["min_price_byn"] is not None and item["max_price_byn"] is not None and item["min_price_byn"] > item["max_price_byn"]:
        raise HTTPException(status_code=400, detail="Минимальная цена выше максимальной")
    existing = next((index for index, query in enumerate(queries) if query.get("profile") == profile), None)
    old = FilterRequest.model_validate(queries[existing]).model_dump() if existing is not None and profile.startswith("mkt_") else None
    if existing is None:
        queries.append(item)
    else:
        queries[existing] = item
    report = None
    ensure_profile(profile)
    worker = workers[profile]
    await stop(profile)
    if old and retention.criteria(old) != retention.criteria(item):
        report = await retention.apply(profile,old,item,lambda: save_config(data))
    else:
        save_config(data)
    if not profile.startswith("mkt_") and states[profile]["ads"]:
        await unread.reset(profile)
    states[profile].update(progress=None, found=0, error="", ads=[], started_at=None, reset_at=None)
    return dict(item,refilter=report) if report else item

@app.delete("/api/filters/{profile}")
async def delete_filter(profile: str):
    if profile == "test":
        raise HTTPException(status_code=400, detail="Системный фильтр «Тест» нельзя удалить")
    data = load_config()
    queries = data.get("queries", [])
    kept = [query for query in queries if query.get("profile") != profile]
    if len(kept) == len(queries):
        raise HTTPException(status_code=404, detail="Фильтр не найден")
    await stop(profile)
    if profile.startswith("mkt_"):
        await market.remove(profile)
        data = load_config()
        kept = [query for query in data.get("queries", []) if query.get("profile") != profile]
    data["queries"] = kept
    save_config(data)
    if profile in states:
        await unread.reset(profile, deleted=True)
    return {"deleted": profile}

@app.get('/model-desk.js')
async def model_desk_script():
    return FileResponse(Path(__file__).with_name('model-desk.js'),media_type='text/javascript')

@app.get('/model-desk.css')
async def model_desk_style():
    return FileResponse(Path(__file__).with_name('model-desk.css'),media_type='text/css')

@app.get("/", response_class=HTMLResponse)
async def home():
    return (Path(__file__).with_name("index.html").read_text(encoding="utf-8")
            .replace("__SPEECH_CURSOR__", str(speech_cursor()))
            .replace("__CATEGORY_TREE__", CATEGORY_JSON)
            .replace("__KUFAR_FIELDS__", FIELD_JSON)
            .replace("__KUFAR_CODES__", CODE_JSON)
            .replace("__REGION_DATA__", REGION_JSON))

@app.get("/sidebar.js")
async def sidebar_script():
    return FileResponse(Path(__file__).with_name("sidebar.js"), media_type="text/javascript")


LAYOUT_PATH = Path(__file__).with_name("data") / "sidebar.json"

import sys
import storage_api
storage_api.apply(sys.modules[__name__])
storage_api.install(sys.modules[__name__])


class Folder(BaseModel):
    name: str = Field(max_length=60)
    folded: bool = False
    ids: list[str] = Field(default_factory=list)


class Sidebar(BaseModel):
    revision: str = ""
    collapsed: bool = False
    folders: list[Folder] = Field(default_factory=list)


@app.get("/api/sidebar")
async def sidebar():
    if not LAYOUT_PATH.exists():
        return Sidebar()
    return Sidebar.model_validate_json(LAYOUT_PATH.read_text(encoding="utf-8"))


@app.put("/api/sidebar")
async def save_sidebar(layout: Sidebar):
    if (await sidebar()).revision != layout.revision:
        raise HTTPException(409, "Папки изменены в другом окне. Обновите страницу.")
    names, ids = set(), set()
    for folder in layout.folders:
        folder.name = folder.name.strip()
        name = folder.name.casefold()
        if name in names or any(not p or p == "test" or p in ids for p in folder.ids) or len(set(folder.ids)) != len(folder.ids):
            raise HTTPException(400, "Папка или фильтр повторяется")
        names.add(name)
        ids.update(folder.ids)
    layout.revision = uuid.uuid4().hex
    LAYOUT_PATH.parent.mkdir(exist_ok=True)
    temp = LAYOUT_PATH.with_suffix("." + layout.revision + ".tmp")
    try:
        temp.write_text(layout.model_dump_json(indent=2), encoding="utf-8")
        temp.replace(LAYOUT_PATH)
    finally:
        temp.unlink(missing_ok=True)
    return layout


class CloneRequest(BaseModel):
    revision: str
    ids: list[str]
    folder: str | None = None


@app.post("/api/clone")
async def clone(request: CloneRequest):
    layout = await sidebar()
    if layout.revision != request.revision:
        raise HTTPException(409, "Обновите страницу перед копированием")
    data = load_config()
    sources = {q["profile"]:q for q in data["queries"] if q["profile"] != "test"}
    if any(key not in sources for key in request.ids):
        raise HTTPException(400, "Фильтр не найден")
    if request.folder is not None:
        name = request.folder.strip()
        if not name or len(name) > 60 or any((g.name or "Без папки").casefold() == name.casefold()
                                             for g in layout.folders):
            raise HTTPException(400, "Введите уникальное имя папки до 60 символов")
        target = Folder(name=name)
        layout.folders.insert(0, target)
    else:
        if len(request.ids) != 1:
            raise HTTPException(400, "Выберите фильтр")
        target = next((g for g in layout.folders if request.ids[0] in g.ids), None)
    copies = []
    for key in dict.fromkeys(request.ids):
        source = sources[key]
        item = dict(source, profile=uuid.uuid4().hex[:12])
        if request.folder is None:
            item["name"] += " (копия)"
        if target:
            target.ids.append(item["profile"])
            target.folded = False
        copies.append(item)
    original = load_config()
    data["queries"].extend(copies)
    save_config(data)
    try:
        await save_sidebar(layout)
    except Exception:
        save_config(original)
        raise
    return {"layout": layout, "copies": copies}


import filter_transfer
filter_transfer.install(sys.modules[__name__])


@app.get("/app.js")
async def frontend_script():
    return FileResponse(Path(__file__).with_name("app.js"), media_type="text/javascript")

class MessageRequest(BaseModel):
    ad_id: str
    text: str

@app.post("/api/message")
async def send_message(request: MessageRequest):
    if not request.text.strip() or len(request.text) > 2000:
        raise HTTPException(status_code=400, detail="Сообщение должно содержать от 1 до 2000 символов")
    if not request.ad_id.isdigit():
        raise HTTPException(status_code=400, detail="Некорректный ID объявления")
    try:
        result = await KufarMessaging(Settings()).send(request.ad_id, request.text.strip())
        return {"ok": True, "conversation_id": result.get("conversation_id"), "message_id": result.get("message_id")}
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

class FeedGroups(BaseModel):
    groups: list[list[str]]
    selected: int = -1
    favorites: bool = False
    negative: bool = False
    market_tab: int = 8
    sale_period: int = Field(default=0, ge=0, le=5)
    market_ids: list[str] = Field(default_factory=list)
    badges: bool = False
    inline_stats: bool = False


def folder_feed(ids):
    import hashlib
    cards = {}
    revision = hashlib.sha256()
    for key in dict.fromkeys(ids):
        if key == "test" or key not in states:
            continue
        state = states[key]
        revision.update(json.dumps([key, state.get("reset_at"), state.get("started_at")]).encode())
        for ad in state["ads"]:
            if not favorites.visible(ad) or not zone.visible(key,ad):
                continue
            uid = str(ad["ad_id"])
            revision.update(json.dumps([uid, ad.get("list_time"), ad.get("price_byn")]).encode())
            if uid not in cards:
                cards[uid] = {**ad, "sources": []}
            cards[uid]["sources"].append(key)
    return {"found": len(cards), "ads": list(cards.values()),
            "reset_at": revision.hexdigest()}


@app.post("/api/status")
async def grouped_status(layout: FeedGroups, profile: str = "test", offset: int = 0,
                         review: str = "",
                         limit: int = 40, known: int = -1, generation: str = "",
                         speech_after: int | None = None):
    index = layout.selected
    if not -1 <= index < len(layout.groups):
        raise HTTPException(400, "Папка не найдена")
    versions, saved_feed = await favorites.read(layout.favorites and not layout.negative)
    if layout.negative:
        _, saved_feed = await favorites.read(True, True)
        layout.favorites = True
    if layout.favorites:
        index = -1
    pending = await unread.snapshot() if layout.badges else None
    if pending and favorites.blocked:
        for ids in pending.values():
            for uid in favorites.blocked:
                ids.pop(uid, None)
    feed = folder_feed(layout.groups[index]) if index >= 0 else saved_feed
    if feed is None and profile.startswith("mkt_"):
        ensure_profile(profile)
        feed = await market.dashboard(profile, layout.market_tab, states[profile])
        if layout.market_tab == 9 and layout.sale_period:
            bounds = (0, 86400, 3 * 86400, 7 * 86400, 30 * 86400, float("inf"))
            lower, upper = bounds[layout.sale_period - 1:layout.sale_period + 1]
            ads = [ad for ad in feed["ads"]
                   if (duration := ad["market"].get("duration")) is not None
                   and lower <= duration < upper]
            feed = dict(feed, ads=ads, found=len(ads),
                        reset_at=f"{feed['reset_at']}-period-{layout.sale_period}")
    if review in ('rated','pending'):
        if feed is None:
            ensure_profile(profile)
            feed=visible_state(states[profile],profile)
        ids=radar.review_ids()
        ads=[card for card in feed['ads'] if (str(card['ad_id']) in ids)==(review=='rated')]
        feed=dict(feed,ads=ads,found=len(ads),reset_at=str(feed.get('reset_at') or feed.get('started_at'))+review+str(hash(frozenset(ids))))
    if layout.market_tab == 9 and feed and feed.get("market_stats"):
        feed = dict(feed, market_stats=dict(feed["market_stats"], withdrawn_found=feed["found"]))
    result = status_page(profile, offset, limit, known, generation, speech_after, feed,
                         summary_only=layout.inline_stats and bool(feed and feed.get('market_stats')))
    if layout.market_ids:
        totals,live = await market.counts(purchase=True, include_live=True)
        result["market_live"] = {key:live.get(key,0) for key in layout.market_ids if key.startswith("mkt_")}
        result["counts"].update({key: totals.get(key, 0) for key in layout.market_ids if key.startswith("mkt_")})
    result["favorite_versions"] = versions
    if layout.favorites and not layout.negative:
        result["favorite_rate"] = await lot_queue.rate_status()
    result["negative_ids"] = sorted(favorites.blocked)
    result["folder_counts"] = [
        feed["found"] if i == index else len({
            str(ad["ad_id"]) for key in ids if key != "test"
            for ad in states.get(key, {}).get("ads", []) if favorites.visible(ad)
        }) for i, ids in enumerate(layout.groups)
    ]
    if pending is not None:
        result["unread"] = unread.badges(pending, layout, profile, feed, states)
    return result


@app.get("/api/status")
async def status(profile: str = "iphone", offset: int = 0, limit: int | None = None,
                 known: int = -1, generation: str = "", speech_after: int | None = None,
                 ):
    return status_page(profile, offset, limit, known, generation, speech_after)


def status_page(profile, offset, limit, known, generation, speech_after, feed=None, *, summary_only=False):
    if feed is None:
        ensure_profile(profile)
    state = feed if feed is not None else visible_state(states[profile],profile)
    if limit is None:
        return state
    current = state.get("reset_at") or state.get("started_at") or ""
    if favorites.revision:
        current = f"{current}-votes-{favorites.revision}"
    if state.get("price_version"):
        current = f"{current}-{state['price_version']}"
    offset = max(0, offset)
    limit = max(0, limit)
    if generation != current:
        previous_offset, offset, limit = offset, 0, 40
        if (feed is not None or state.get("price_version")) and known >= 0:
            limit = max(40, previous_offset + max(0, state["found"] - known))
    elif known != state["found"]:
        # Refresh the loaded prefix when new arrivals shift page boundaries.
        offset, limit = 0, max(40, offset + min(40, max(0, state["found"] - known)))
    if feed is not None and limit and not state.get("favorites") and not state.get("market_stats"):
        def published(ad):
            value = parse_timestamp(ad.get("list_time"))
            return value.timestamp() if value else float("-inf")
        state["ads"].sort(key=published, reverse=True)
    return {**state, "ads": [] if summary_only else state["ads"][offset:offset + limit],
            "speech": list(announcements(speech_after)) if speech_after is not None else [],
            "counts": {} if summary_only else {key: visible_state(value,key)["found"] for key, value in states.items() if key != "test"},
            "active": [key for key, value in states.items() if value["running"]],
            "timers": filter_timers(),
            "scan_stats": {key: {k: state["progress"].get(k) for k in ("pages", "rows", "elapsed", "interval")}
                           for key, state in states.items() if state.get("progress")},
            "offset": offset, "generation": current}

@app.post("/api/start")
async def start(profile: str = "iphone"):
    ensure_profile(profile)
    if profile == "test":
        raise HTTPException(status_code=400, detail="Фильтр «Тест» предназначен только для проверки сообщений")
    worker = workers[profile]
    if worker["task"] is None or worker["task"].done():
        core = sys.modules[__name__]
        now = datetime.now(timezone.utc)
        query = next((q for q in load_config().get("queries", []) if q.get("profile") == profile), {})
        if not query:
            raise HTTPException(404,"Фильтр не найден")
        try:
            bounds(query.get("period", {}), now)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not profile.startswith("mkt_") and states[profile]["ads"]:
            await unread.reset(profile, restarting=True)
        states[profile].update(next_check=None, progress=None, running=False, error="", found=0, ads=[], started_at=now.isoformat(), reset_at=None)
        search_session.remember(core,profile)
        search_session.launch(core,profile)
    return {"running": True}

@app.post("/api/stop")
async def stop(profile: str = "iphone"):
    ensure_profile(profile)
    worker = workers[profile]
    if worker["task"] is not None:
        search_session.forget(sys.modules[__name__],profile)
    task = worker["task"]
    if worker["stop"] is not None:
        worker["stop"].set()
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    if worker["task"] is task:
        states[profile]["running"] = False
    return {"running": False}

@app.post("/api/reset")
async def reset_ads(profile: str = "iphone"):
    ensure_profile(profile)
    if profile == "test":
        raise HTTPException(status_code=400, detail="В тестовом фильтре нет найденных объявлений для сброса")
    states[profile].update(found=0, ads=[], error="", reset_at=datetime.now(timezone.utc).isoformat())
    if states[profile]["running"]:
        search_session.scheduled(sys.modules[__name__],profile)
    await unread.reset(profile)
    return {"cleared": True}

@app.post("/api/clear-ads")
async def clear_ads(profile: str = "iphone"):
    ensure_profile(profile)
    states[profile].update(found=0, ads=[], error="", reset_at=datetime.now(timezone.utc).isoformat())
    if states[profile]["running"]:
        search_session.scheduled(sys.modules[__name__],profile)
    await unread.reset(profile)
    return {"cleared": True}
