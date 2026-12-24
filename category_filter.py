"""Kufar categoryTree v35. Resolve saved filters without rewriting user settings."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).parent
CODES = json.loads((ROOT / "category_codes.json").read_text(encoding="utf-8"))
SECTIONS = json.loads((ROOT / "categories.json").read_text(encoding="utf-8"))
ITEMS = {}


def prepare_menu():
    from collections import Counter

    groups = {s["name"]: s["subcategories"] for s in SECTIONS}
    # The original export placed the services menu before the auto links.
    cars = groups["Авто и запчасти"]
    services = [i for i in cars if urlsplit(i.get("url", "")).netloc == "www.kufar.by"]
    if services and not any(i.get("url") for i in groups["Услуги"]):
        groups["Услуги"][:] = services
        cars[:] = [i for i in cars if i not in services]

    for section, items in groups.items():
        codes = CODES[section]
        counts = Counter(i["name"] for i in items)
        group = section
        for item in items:
            name = item["name"]
            if name in codes and counts[name] == 1:
                group = name
                if not item.get("cat"):
                    item["cat"] = codes[name]
            if counts[name] > 1:
                label = f"{name} — {group}"
                if (section, label) in ITEMS:
                    label += " (" + urlsplit(item["url"]).path.split("/")[-1] + ")"
                item["name"] = label
            ITEMS[section, item["name"]] = item
        for name, code in codes.items():
            if (section, name) not in ITEMS:
                item = {"name": name, "cat": code}
                items.append(item)
                ITEMS[section, name] = item


prepare_menu()
RESOLVED = {}


def combine(codes):
    codes = list(dict.fromkeys(codes))
    return codes[0] if len(codes) == 1 else "v.or:" + ",".join(codes)


async def resolve_category(client, query):
    section = query.get("section")
    sub = query.get("subcategory")
    if query.get("category") or not (section or sub):
        return {}
    if section not in CODES:
        raise ValueError("Выберите раздел из справочника Kufar или укажите код категории")
    codes = CODES[section]
    if not sub:
        return {"cat": combine(codes.values())}

    item = ITEMS.get((section, sub), {})
    if item.get("cat"):
        return {**item.get("params", {}), "cat": item["cat"]}
    if sub in codes:
        return {"cat": codes[sub]}

    # Nested menu links may encode an extra filter, e.g. truck parts.
    url = item.get("url", "")
    if url in RESOLVED:
        return RESOLVED[url]
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in {"www.kufar.by", "auto.kufar.by"}:
        raise ValueError("Уточните подкатегорию или укажите её код Kufar")
    response = await client.get(url, follow_redirects=True)
    response.raise_for_status()
    match = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', response.text, re.S)
    route = json.loads(match[1]).get("query", {}) if match else {}
    if not route.get("cat"):
        raise ValueError("Kufar не вернул код подкатегории " + sub)
    # Catalog links use Minsk as an example. Location comes from the user's filter.
    skip = {"rgn", "ar", "gtsy", "elementType", "source_url", "query", "cursor",
            "page", "size", "sort", "lang", "cur", "typ", "prc"}
    result = {k: v for k, v in route.items() if k not in skip and isinstance(v, str)}
    if "cat" not in result:
        raise ValueError("Неверный код подкатегории " + sub)
    RESOLVED[url] = result
    return result


async def search_scopes(client, query):
    """Expand linked choices without mixing parameters from different categories."""
    from resale import AREAS
    import resale_zone
    query = resale_zone.normalize(dict(query))
    locations = query.get("locations")
    if not locations and query.get("region") == "minsk_plus":
        locations = {"7": [], "5": sorted(AREAS)}
    if not locations:
        locations = {query.get("region", ""): query.get("area") or []}

    categories = query.get("categories")
    variants = [{}]
    if categories:
        grouped = {}
        for section, children in categories.items():
            # A fully checked group is equivalent to its parent.
            if children and {sub for root, sub in ITEMS if root == section} == set(children):
                children = []
            for child in children or [""]:
                params = await resolve_category(client, {"section":section, "subcategory":child})
                key = tuple(sorted((k, v) for k, v in params.items() if k != "cat"))
                grouped.setdefault(key, []).extend(str(params["cat"]).removeprefix("v.or:").split(","))
        variants = []
        for key, codes in grouped.items():
            unique = list(dict.fromkeys(codes))
            for i in range(0, len(unique), 40):
                variants.append(dict(section="", subcategory="", category=combine(unique[i:i+40]),
                                     category_params=dict(key)))

    for region, areas in locations.items():
        area = [combine(areas)] if areas else []
        for variant in variants:
            yield dict(query, region=region, area=area, **variant)
