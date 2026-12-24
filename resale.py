import asyncio
import json
import re
from datetime import timedelta, timezone
from pathlib import Path
import httpx
import mowing
import resale_zone as zone

MARKERS = ("срочно", "переезд", "после ремонта", "освобождаю гараж", "закрытие", "торг")
AREAS = {"142", "158", "182", "143", "180", "94", "144"}
LAYOUT = Path(__file__).with_name("data") / "sidebar.json"


def folder_name(profile):
    if LAYOUT.exists():
        groups = json.loads(LAYOUT.read_text(encoding="utf-8"))["folders"]
        for group in groups:
            if profile in group["ids"]:
                return group["name"] or "Без папки"
    return "Без папки"


def normalize(value):
    return " ".join(value.casefold().replace("ё", "е").replace("ä", "a").split())


def contains(text, phrase):
    word = normalize(phrase)
    if not word:
        return False
    if word in ("опт", "торг", "mig", "lux", "ип"):
        return bool(re.search(r"(?<!\w)" + word + r"(?!\w)", text))
    return word in text


def candidate(q, ad):
    if zone.applies(q.get("profile")):
        if not zone.accepts(q,ad,ad.subject):
            return False
    else:
        if q.get("region") == "minsk_plus" and not (
                ad.region_code == "7" or (ad.region_code == "5" and ad.area_code in AREAS)):
            return False
        if q.get("only_private") and (ad.is_company or not ad.private_confirmed):
            return False
        if q.get("only_non_private") and not ad.is_company:
            return False
    if not q.get("only_free"):
        low, high = q.get("min_price_byn"), q.get("max_price_byn")
        if (low is not None and ad.price_byn < low) or (high is not None and ad.price_byn > high):
            return False
    limits = q.get("limits") or {}
    if q.get("spec") in mowing.SPECS:
        return True  # Match keywords after fetching the description.
    title = normalize(ad.subject)
    keys = q.get("text_words")
    if keys and not any(contains(title, key) for key in keys):
        return False
    if not limits.get("enabled",True):
        return True
    def in_range(number, lower, upper):
        lo, hi = limits.get("minimum",lower),limits.get("maximum",upper)
        return (lo is None or number>=lo) and (hi is None or number<=hi)
    if q.get("spec") == "2_2":
        power = re.search(r"(\d+(?:[.,]\d+)?)\s*квт", title)
        if power and not in_range(float(power[1].replace(",", ".")),3,6):
            return False
    if q.get("spec") == "4_3":
        radius = re.findall(r"[rр]\s*(\d{2})", title)
        if radius and not any(in_range(int(r),17,20) for r in radius):
            return False
    return True


def allowed(q, text, ad=None):
    if zone.applies(q.get("profile")) and ad is not None:
        if not zone.accepts(q,ad,text):
            return False
    elif q.get("only_private") and re.search(r"\b(?:ип|ооо|чуп|магазин|индивидуальный предприниматель)\b", text):
        return False
    if q.get("spec") in mowing.SPECS:
        return ad is not None and mowing.matches(q, ad, text)
    return not any(contains(text, word) for word in q.get("exclude_words", []))


async def description(client, ad):
    if ad.description and not getattr(ad, "snippet", False):
        return ad.description
    item=await item_data(client, ad.ad_id)
    if hasattr(ad,"seller_ref"):
        ad.seller_ref=str(item.get("account_id") or ad.seller_ref)
        ad.seller_count=item.get("seller_count")
    if hasattr(ad,"gallery_urls"):
        ad.gallery_urls=tuple(dict.fromkeys((*ad.gallery_urls,
            *("https://rms.kufar.by/v1/gallery/"+i["path"].lstrip("/") for i in item.get("images") or []
              if isinstance(i,dict) and isinstance(i.get("path"),str)))))
    return item["body"] or ""


async def item_data(client, ad_id):
    if not ad_id.isdecimal():
        raise ValueError("Некорректный ID объявления")
    import traffic
    response = await traffic.get("items",client,"https://www.kufar.by/item/" + ad_id,
                                follow_redirects=True, timeout=8)
    response.raise_for_status()
    match = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', response.text, re.S)
    if not match:
        raise ValueError("Kufar не вернул описание")
    state = json.loads(match[1])["props"]["initialState"]
    item = state["adView"]["data"]["initial"]
    seller = (state.get("sellerBlock") or {}).get("data") or {}
    count = re.sub(r"\s+", "", str(seller.get("amountUserAds") or ""))
    if re.fullmatch("[0-9]{1,7}", count):
        item["seller_count"] = int(count)
    if str(item["ad_id"]) != ad_id:
        raise ValueError("Объявление недоступно")
    return item


_rate = None
_rate_lock = asyncio.Lock()
_next = 0


async def usd_rate():
    async with _rate_lock:
        return await _load_rate()


async def _load_rate():
    global _rate, _next
    now = asyncio.get_running_loop().time()
    if now >= _next:
        _next = now + 60
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get("https://api.nbrb.by/exrates/rates/USD?parammode=2")
                response.raise_for_status()
                result = response.json()
                _rate = result["Cur_OfficialRate"] / result["Cur_Scale"]
                _next = now + 900
        except (httpx.HTTPError, ValueError, KeyError, TypeError, ZeroDivisionError):
            _rate = None
    return _rate


async def enrich(card, query, published, parent):
    text = normalize(card["subject"] + " " + card["description"])
    rate = await usd_rate()
    card.update(folder=parent, instrument=query["name"],
                markers=(mowing.markers(query["spec"], text) if query.get("spec") in mowing.SPECS
                         else [w for w in MARKERS if contains(text, w)]),
                usd=round(card["price_byn"] / rate, 2) if rate else None,
                published=published.astimezone(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M"))
    if query.get("spec") in mowing.SPECS:
        card["notification_folder"] = "Техника для покоса"


# Coalesce simultaneous searches for the same page across independent tools.
_pages = {}
_locks = {}


async def shared_page(client, query, size, cursor):
    key = (json.dumps(query, sort_keys=True), size, cursor)
    now = asyncio.get_running_loop().time()
    for old in [k for k, (expiry, _) in _pages.items() if expiry <= now]:
        _pages.pop(old, None)
    lock = _locks.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            if key not in _pages:
                result = await client._page(query, size, cursor)
                _pages[key] = (now + 15, result)
            return _pages[key][1]
    finally:
        _locks.pop(key, None)
