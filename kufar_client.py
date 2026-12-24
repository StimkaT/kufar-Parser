import asyncio, random
from dataclasses import dataclass
import logging
import httpx
from html.parser import HTMLParser
from category_filter import resolve_category


def usable_title(value):
    title = (value or "").strip()
    return title if any(ch not in ".…" and not ch.isspace() for ch in title) else ""


class ItemTitle(HTMLParser):
    def __init__(self):
        super().__init__()
        self.collecting = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "h1" and dict(attrs).get("data-name") == "av_title":
            self.collecting = True

    def handle_data(self, data):
        if self.collecting:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "h1":
            self.collecting = False


@dataclass
class Ad:
    ad_id: str
    subject: str
    description: str
    price_byn: float
    list_time: str
    area_name: str
    region_name: str
    ad_link: str
    image_url: str | None
    is_company: bool
    is_free: bool = False
    region_code: str = ""
    area_code: str = ""
    private_confirmed: bool = False
    snippet: bool = False
    equipment: str = ""
    category_code: str = ""
    attributes: dict | None = None
    seller_ref: str = ""
    seller_count: int | None = None
    trade_facts: dict | None = None
    gallery_urls: tuple = ()

class SearchPage(list):
    """Keep the upstream count with the page, including shared searches."""
    total = None


class KufarClient:
    base_url = "https://cre-api.kufar.by/ads-search/v1/engine/v1/search/rendered-paginated"
    def __init__(self, timeout=20, proxy=None):
        self._titles = {}
        self.client = httpx.AsyncClient(timeout=timeout, proxy=proxy or None, headers={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36", "Referer":"https://www.kufar.by/", "Origin":"https://www.kufar.by", "Accept":"application/json, text/plain, */*", "Accept-Language":"ru-RU,ru;q=0.9"})

    async def search(self, query, size=30):
        ads, _ = await self._page(query, size)
        return ads

    async def pages(self, query, size=30):
        cursor = None
        visited = set()
        while True:
            if query.get("resale"):
                from resale import shared_page
                search = {k: query[k] for k in ("section", "subcategory", "category", "category_params", "region", "area",
                          "query_text", "only_free") if query.get(k)}
                ads, cursor = await shared_page(self, search, max(size, 100), cursor)
            else:
                ads, cursor = await self._page(query, size, cursor)
            yield ads
            if not cursor:
                return
            if cursor in visited:
                raise ValueError("Kufar повторил указатель страницы, проверка неполная")
            visited.add(cursor)

    async def _page(self, query, size, cursor=None, *, sweep=False):
        params = {"cur": "BYR", "lang": "ru", "sort": "lst.d", "size": size, "typ": "sell"}
        params.update(await resolve_category(self.client, query))
        for key in ("cat", "rgn", "ar"):
            value = query.get({"cat":"category", "rgn":"region", "ar":"area"}[key])
            if key == "ar" and isinstance(value, (list, tuple)):
                value = ",".join(str(part).strip() for part in value if str(part).strip())
            if value: params[key] = value
        for key, value in (query.get("category_params") or {}).items():
            if key not in {"cat", "query", "rgn", "ar", "gtsy", "elementType", "source_url"} and value not in (None, ""):
                params[str(key)] = str(value)
        search_text = (query.get("query_text") or "").strip()
        if search_text: params["query"] = search_text
        if query.get("only_free"):
            params["prc"] = "r:0,0"
        elif query.get("min_price_byn") is not None or query.get("max_price_byn") is not None:
            minimum = query.get("min_price_byn")
            maximum = query.get("max_price_byn")
            params["prc"] = f"r:{int((0 if minimum is None else minimum) * 100)},{int((1000000 if maximum is None else maximum) * 100)}"
        if cursor:
            params["cursor"] = cursor
        for attempt in range(4):
            try:
                import traffic
                response = await traffic.get("search",self.client,self.base_url,params=params)
                if response.status_code == 429: raise httpx.HTTPStatusError("rate limited", request=response.request, response=response)
                response.raise_for_status()
                payload = response.json()
                pagination = payload.get("pagination") if isinstance(payload, dict) else None
                pages = (pagination or {}).get("pages") or []
                following = next((p.get("token") for p in pages if p.get("label") == "next"), None)
                page = SearchPage(self._map(item) for item in self._items(payload))
                import bulk_check, time
                if await bulk_check.reconcile(page, time.time()) is False and sweep:
                    raise RuntimeError("Не удалось сохранить страницу сверки")
                if isinstance(payload, dict) and isinstance(payload.get("total"), int):
                    page.total = payload["total"]
                return page, following
            except (httpx.HTTPError, ValueError):
                if sweep or attempt == 3: raise
                logging.warning("Повтор загрузки страницы Kufar, попытка %d из 4", attempt + 2)
                await asyncio.sleep(2 ** attempt + random.random())
        return [], None

    def _items(self, payload):
        if isinstance(payload, list): return payload
        for key in ("ads", "items", "listings", "data"):
            value = payload.get(key) if isinstance(payload, dict) else None
            if isinstance(value, list): return value
            if isinstance(value, dict) and isinstance(value.get("items"), list): return value["items"]
        raise ValueError("В ответе Kufar нет списка объявлений")

    def _map(self, item):
        def value(*keys, default=""):
            for key in keys:
                result = item.get(key)
                if result is not None: return result
            return default
        ad_id = str(value("ad_id", "id", "adId")); link = value("ad_link", "url", "link", default=f"https://www.kufar.by/item/{ad_id}")
        raw_price = value("price_byn", "price", default=0); raw_price = raw_price.get("amount", 0) if isinstance(raw_price, dict) else raw_price
        images = value("images", default=[]); image = value("image", "image_url", "photo", default=None)
        if not image and images and isinstance(images[0], dict) and images[0].get("path"):
            image = "https://rms.kufar.by/v1/gallery/" + images[0]["path"].lstrip("/")
        params = value("ad_parameters", default=[])
        fields = {p["p"]:p for p in (params or []) if isinstance(p, dict) and "p" in p}
        region, area = fields.get("region", {}), fields.get("area", {})
        location = " · ".join(str(p["vl"]) for p in (region, area) if p.get("vl"))
        import resale_zone
        company = value("company_ad", "is_company", "isCompany", default=None)
        private = str(company).lower() in ("false", "0") or (
            company is None and item.get("seller_type") == "private")
        business = company is not None and not private or item.get("seller_type") in ("company","business","ip")
        return Ad(ad_id, str(value("subject", "title")), str(value("body", "description", "body_short")), float(raw_price or 0) / 100, str(value("list_time", "listTime")), location, str(region.get("vl", "")), str(link), image, business,
                  is_free=str(item.get("remuneration_type")) == "2" and not float(raw_price or 0),
                  region_code=str(region.get("v", "")), area_code=str(area.get("v", "")),
                  private_confirmed=private and not business,
                  equipment=str(fields.get("agricultural_machinery", {}).get("vl") or ""),
                  category_code=str(value("category","cat","category_id")),
                  seller_count=item.get("seller_count"),
                  seller_ref=str(item.get("account_id") or item.get("seller_id") or ""),
                  trade_facts=resale_zone.metadata(item),
                  gallery_urls=tuple("https://rms.kufar.by/v1/gallery/"+i["path"].lstrip("/")
                      for i in (images or []) if isinstance(i,dict) and isinstance(i.get("path"),str)),
                  attributes={k:v["v"] for k,v in fields.items() if "v" in v},
                  snippet=not bool(item.get("body") or item.get("description")))

    async def card_title(self, ad):
        title = usable_title(ad.subject)
        if title:
            return title
        if not ad.ad_id.isdecimal():
            return "Без названия"
        now = asyncio.get_running_loop().time()
        expires, cached = self._titles.get(ad.ad_id, (0, ""))
        if expires > now:
            return cached
        try:
            import traffic
            response = await traffic.get("items",self.client,
                f"https://www.kufar.by/item/{ad.ad_id}",
                headers={"Accept": "text/html"}, timeout=3,
            )
            response.raise_for_status()
            parser = ItemTitle()
            parser.feed(response.text)
            parser.close()
            title = usable_title("".join(parser.parts))
        except (httpx.HTTPError, ValueError):
            title = ""
        if len(self._titles) >= 512:
            self._titles.pop(next(iter(self._titles)))
        result = title or "Без названия"
        self._titles[ad.ad_id] = (now + (600 if title else 60), result)
        return result

    async def close(self): await self.client.aclose()

