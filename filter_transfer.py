"""Portable Kufar Monitor filters. Files never carry live profile identifiers."""
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field

from publication_period import bounds


class Strict(BaseModel, extra="forbid", strict=True):
    pass


class Group(Strict):
    name: str = Field(max_length=60)
    folded: bool = False
    filters: list[dict]


class Bundle(Strict):
    format: Literal["kufar-monitor/1"]
    kind: Literal["filter","folder","all"]
    folders: list[Group]
    analytics: list[dict]


def unique(name, used, limit=None):
    value = name
    i = 1
    while value.casefold() in used:
        suffix = " (копия)" if i == 1 else f" (копия {i})"
        value = (name[:limit-len(suffix)] if limit else name) + suffix
        i += 1
    used.add(value.casefold())
    return value


def install(core):
    keys = set(core.FilterRequest.model_fields) - {"profile"}
    period_keys = {"mode","start","minutes","end"}

    def portable(q):
        result = {k:v for k,v in q.items() if k in keys}
        if "period" in result:
            result["period"] = {k:v for k,v in result["period"].items() if k in period_keys}
        return result

    @core.app.get("/api/filters/export")
    async def download(kind: Literal["filter","folder","all"], key: str="", revision: str=""):
        layout = await core.sidebar()
        if kind != "filter" and revision != layout.revision:
            raise HTTPException(409,"Список папок изменился. Обновите страницу.")
        entries = {q["profile"]: portable(q) for q in core.load_config().get("queries",[])
                   if q["profile"] != "test" and (kind != "filter" or key == q["profile"])}
        analytics = [entries.pop(p) for p in list(entries) if p.startswith("mkt_")]
        groups = []
        if kind == "filter":
            if entries:
                groups.append(Group(name="",filters=list(entries.values())))
            elif not analytics:
                raise HTTPException(404,"Фильтр не найден")
        else:
            loose = None
            for folder in layout.folders:
                if kind == "folder" and (not key or key != folder.name):
                    continue
                group = Group(name=folder.name,folded=folder.folded,
                              filters=[entries.pop(p) for p in folder.ids if p in entries])
                groups.append(group)
                if not group.name:
                    loose = group
            if kind == "folder":
                if not groups:
                    raise HTTPException(404,"Папка не найдена")
                analytics = []
            elif loose:
                loose.filters.extend(entries.values())
            else:
                groups.append(Group(name="",filters=list(entries.values())))
        return Bundle(format="kufar-monitor/1",kind=kind,folders=groups,analytics=analytics)

    @core.app.post("/api/filters/import")
    async def upload(bundle: Bundle, revision: str=""):
        layout = await core.sidebar()
        if layout.revision != revision:
            raise HTTPException(409,"Список папок изменился. Обновите страницу.")
        data = core.load_config()
        queries = data.setdefault("queries",[])
        names = {q["name"].casefold() for q in queries}
        folders = {g.name.casefold() for g in layout.folders} | {"без папки"}
        copies = []
        def add(raw, market=False):
            if (raw.keys()-keys or not isinstance(raw.get("period",{}),dict)
                    or raw.get("period",{}).keys()-period_keys):
                raise ValueError()
            q = core.FilterRequest.model_validate(raw, strict=True)
            if not q.name.strip() or (q.only_private and q.only_non_private):
                raise ValueError()
            if q.resale and not 60 <= q.interval_seconds <= 300:
                raise ValueError()
            if any(not r.isdecimal() or any(not v.isdecimal() for v in vs)
                   for r,vs in q.locations.items()):
                raise ValueError()
            if not q.only_free and None not in (q.min_price_byn,q.max_price_byn) and q.min_price_byn > q.max_price_byn:
                raise ValueError()
            bounds(q.period,datetime.now(timezone.utc))
            profile = ("mkt_" if market else "") + uuid4().hex[:20]
            copies.append(dict(raw,profile=profile,name=unique(q.name.strip(),names)))
            return profile

        groups = bundle.folders
        loose = next((g for g in layout.folders if not g.name),None)
        try:
            if bundle.kind=="filter" and not (
                (len(groups)==1 and not groups[0].name and len(groups[0].filters)==1 and not bundle.analytics)
                or (not groups and len(bundle.analytics)==1)):
                raise ValueError()
            if bundle.kind=="folder" and (len(groups)!=1 or not groups[0].name.strip() or bundle.analytics):
                raise ValueError()
            if len({g.name.strip().casefold() for g in groups}) != len(groups):
                raise ValueError()
            if sum(len(g.filters) for g in groups)+len(bundle.analytics)>10000:
                raise ValueError()
            # Preserve the implicit order of filters not yet in sidebar.json.
            placed = {p for g in layout.folders for p in g.ids}
            missing = [q["profile"] for q in queries if q["profile"] not in placed
                       and q["profile"]!="test" and not q["profile"].startswith("mkt_")]
            if missing:
                if loose is None:
                    loose = core.Folder(name="")
                    layout.folders.append(loose)
                loose.ids.extend(missing)
            for group in groups:
                if group.name and not group.name.strip():
                    raise ValueError()
                if not group.name and loose is not None:
                    target = loose
                else:
                    name = unique(group.name.strip(),folders,60) if group.name else ""
                    target = core.Folder(name=name,folded=group.folded)
                    layout.folders.append(target)
                target.ids.extend(add(q) for q in group.filters)
            for item in bundle.analytics:
                add(item,True)
        except (ValueError,TypeError,OverflowError) as exc:
            raise HTTPException(400,"Проверьте структуру файла и параметры фильтров") from exc
        original = core.load_config()
        queries.extend(copies)
        core.save_config(data)
        try:
            await core.save_sidebar(layout)
        except Exception:
            core.save_config(original)
            raise
        for item in copies:
            core.ensure_profile(item["profile"])
        return dict(layout=layout,copies=copies)
