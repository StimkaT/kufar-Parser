"""Persist analytics progress and retain discarded memberships for seven days."""
import asyncio
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException

import category_filter
import market
import resale

import resale_zone as zone
from publication_period import bounds

WEEK = 7 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_progress(
    profile TEXT PRIMARY KEY, criteria TEXT NOT NULL, started REAL, success REAL);
CREATE TABLE IF NOT EXISTS recycling(
    profile TEXT, fid INTEGER, expires REAL NOT NULL, PRIMARY KEY(profile,fid),
    FOREIGN KEY(profile,fid) REFERENCES membership(profile,fid) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS recycling_expiry ON recycling(expires);
CREATE TABLE IF NOT EXISTS review(
    profile TEXT, fid INTEGER, rule TEXT NOT NULL, checked REAL, PRIMARY KEY(profile,fid),
    FOREIGN KEY(profile,fid) REFERENCES membership(profile,fid) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS market_deleted AFTER DELETE ON membership BEGIN
    UPDATE revisions SET rev=rev+1 WHERE profile=OLD.profile;
END;
"""


def criteria(q):
    if zone.applies(q.get('profile')):
        q=dict(q,trade_scope='unified-v2',purchase=None,only_private=False,only_non_private=False)
    return json.dumps({k:v for k,v in q.items() if k not in
                       ("name","profile","interval_seconds") and v is not False and v not in (None,"",[],{})},
                      sort_keys=True, ensure_ascii=False)


async def resume(profile, q, launch):
    async with market.connect() as db:
        # A reset fences the interrupted pass only. Older versions could also
        # leave a successful checkpoint after scanning with that fence.
        await db.execute("BEGIN IMMEDIATE")
        cleared = await db.execute("DELETE FROM market_reset WHERE profile=?", (profile,))
        if cleared.rowcount:
            await db.execute("DELETE FROM scan_progress WHERE profile=?", (profile,))
        rows = await db.execute_fetchall(
            "SELECT started,success FROM scan_progress WHERE profile=? AND criteria=?",
            (profile,criteria(q)))
        if not rows:
            # Even an interrupted first scan must retain its original lower bound.
            await db.execute("INSERT OR REPLACE INTO scan_progress VALUES(?,?,?,NULL)",
                             (profile,criteria(q),launch.timestamp()))
        await db.commit()
        ids = await db.execute_fetchall("""SELECT ad_id FROM favorites f JOIN membership m
            ON m.fid=f.id WHERE profile=?""",(profile,))
    if rows:
        launch = datetime.fromtimestamp(rows[0][0],timezone.utc)
    last = datetime.fromtimestamp(rows[0][1],timezone.utc) if rows and rows[0][1] else None
    return launch, last, {uid for uid, in ids}


async def checkpoint(profile, q, launch, scan):
    async with market.connect() as db:
        await db.execute("""INSERT OR REPLACE INTO scan_progress
                            SELECT ?,?,?,? WHERE NOT EXISTS
                            (SELECT 1 FROM market_reset WHERE profile=?)""",
                         (profile,criteria(q),launch.timestamp(),scan.timestamp(),profile))
        await db.commit()


async def rule_for(old, new):
    now = datetime.now(timezone.utc)
    rule = dict(query=new)
    if old.get("period",{}) != new.get("period",{}):
        start,end = bounds(new.get("period",{}),now)
        rule.update(start=start.timestamp(),end=end.timestamp() if end else None)
    if any(old.get(k)!=new.get(k) for k in ("category","categories","category_params","section","subcategory")):
        variants = []
        try:
            async for scope in category_filter.search_scopes(None,new):
                params = await category_filter.resolve_category(None,scope)
                params.update(scope.get("category_params") or {})
                code = scope.get("category") or params.pop("cat","")
                if code or params:
                    variants.append([str(code).removeprefix("v.or:").split(",") if code else [],params])
        except (ValueError,AttributeError):
            variants = [([],{"unresolved":"?"})]
        rule["categories"] = variants
    rule["location"] = any(old.get(k)!=new.get(k) for k in ("region","area","locations"))
    rule["seller"] = any(old.get(k)!=new.get(k) for k in ("only_private","only_non_private"))
    return rule


def matches(rule, card, details, summary):
    q = rule["query"]
    facts = {**card.get("facts",{}),**details.get("facts",{})}
    price = summary.get("price")
    if price is None:
        price = card.get("price_byn")
    missing = False
    if "start" in rule and (card["published_ts"] < rule["start"] or
                           rule["end"] and card["published_ts"] > rule["end"]):
        return False
    if q.get("only_free"):
        if card.get("is_free") is False:
            return False
        missing |= "is_free" not in card
    elif price is not None:
        if q.get("min_price_byn") is not None and price < q["min_price_byn"]:
            return False
        if q.get("max_price_byn") is not None and price > q["max_price_byn"]:
            return False
    elif q.get("min_price_byn") or q.get("max_price_byn"):
        missing = True
    if zone.applies(q.get("profile")):
        q=dict(q,only_private=False,only_non_private=False,locations={},region='',area=[])
    company = facts.get("is_company")
    if company is None:
        missing |= rule["seller"] and bool(q.get("only_private") or q.get("only_non_private"))
    elif q.get("only_private") and facts.get("private_confirmed") is False:
        return False
    elif (company and q.get("only_private")) or (not company and q.get("only_non_private")):
        return False

    region,area = facts.get("region_code",""),facts.get("area_code","")
    if rule["location"]:
        locations = q.get("locations") or {q.get("region",""):q.get("area",[])}
        if q.get("region") == "minsk_plus":
            locations = {"7":[], "5":list(resale.AREAS)}
        if "" not in locations:
            if not region:
                missing = True
            elif region not in locations:
                return False
            elif locations[region]:
                if not area:
                    missing = True
                elif area not in locations[region]:
                    return False
    if rule.get("categories"):
        cat = facts.get("category")
        params = facts.get("params",{})
        unknown = False
        if not str(cat).isdecimal():
            cat = None
        else:
            cat = str(cat)
        for codes, wanted in rule["categories"]:
            if codes and cat and cat not in codes:
                continue
            if any(k in params and str(params[k]) not in str(v).removeprefix("v.or:").split(",")
                   for k,v in wanted.items() if not str(v).startswith("r:")):
                continue
            if (codes and not cat) or any(k not in params or str(v).startswith("r:") for k,v in wanted.items()):
                unknown = True
                continue
            break
        else:
            if not unknown:
                return False
            missing = True

    title = details.get("title") or facts.get("title") or card.get("subject","")
    body = details.get("description") or card.get("description") or ""
    text = (title+" "+body).casefold()
    partial = not body or (facts.get("snippet",False) and not details.get("complete"))
    if q.get("resale"):
        ad = SimpleNamespace(subject=title, description=body, region_code=region, area_code=area,
            is_company=bool(company),private_confirmed=facts.get("private_confirmed",True),
            trade_facts=facts,price_byn=price or 0,equipment=facts.get("equipment",""),is_free=card.get("is_free",False))
        if not resale.candidate(dict(q,region=""),ad):
            return False
        text = resale.normalize(text)
        if not resale.allowed(q,text,ad):
            return None if partial else False
    else:
        if any(s.casefold() in text for s in q.get("exclude_words",[]) if s.strip()):
            return False
        words = [s.casefold() for s in q.get("text_words",[]) if s.strip()]
        if words and not any(s in text for s in words):
            return None if partial else False
    query = q.get("query_text","").casefold().strip()
    if any(s.casefold() not in text for s in q.get("category_words",[]) if s.strip()) or (
            query and not all(s in text for s in query.split())):
        return None if partial else False
    return None if missing else True

ROWS = """SELECT m.fid,f.snapshot,w.details,w.summary,coalesce(w.checked,0),m.profile,r.rule
          FROM membership m JOIN favorites f ON f.id=m.fid LEFT JOIN watches w ON w.fid=m.fid
          LEFT JOIN review r ON r.profile=m.profile AND r.fid=m.fid """


async def discard(db,profile,ids,expires):
    await db.executemany("INSERT OR IGNORE INTO recycling VALUES(?,?,?)",
                         [(profile,fid,expires) for fid in ids])
    await db.executemany("UPDATE membership SET disposition=3 WHERE profile=? AND fid=? AND disposition=0",
                         [(profile,fid) for fid in ids])
    await db.executemany("DELETE FROM review WHERE profile=? AND fid=?",[(profile,fid) for fid in ids])


async def apply(profile,old,new,save):
    rule = await rule_for(old,new)
    # A previous incomplete review can still need location, seller or category data.
    async with market.connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        rows = await db.execute_fetchall(ROWS+" WHERE m.profile=? AND m.disposition=0",(profile,))
        pending,removed = [],[]
        for fid,raw,details,summary,checked,_,previous in rows:
            current = rule.copy()
            if previous:
                prior = json.loads(previous)
                for key in ("location","seller"):
                    current[key] |= prior[key]
                if "categories" not in current and "categories" in prior:
                    current["categories"] = prior["categories"]
            result = matches(current,json.loads(raw),json.loads(details or "{}"),json.loads(summary or "{}"))
            if result is False:
                removed.append(fid)
            elif result is None:
                pending.append((profile,fid,json.dumps(current,ensure_ascii=False),checked))
        await db.execute("DELETE FROM review WHERE profile=?",(profile,))
        await db.executemany("INSERT INTO review VALUES(?,?,?,?)",pending)
        await discard(db,profile,removed,time.time()+WEEK)
        await db.execute("DELETE FROM scan_progress WHERE profile=?",(profile,))
        save()
        await db.commit()
    return dict(total=len(rows), kept=len(rows)-len(removed)-len(pending),
                removed=len(removed), pending=len(pending))


async def reconsider(db):
    rows = await db.execute_fetchall(ROWS+"""
        WHERE m.disposition=0 AND w.checked>r.checked LIMIT 64""")
    # Use the profile alongside the lot id, as one lot may have several rules.
    for fid,raw,details,summary,checked,profile,encoded in rows:
        result = matches(json.loads(encoded),json.loads(raw),json.loads(details or "{}"),json.loads(summary or "{}"))
        if result is False:
            await discard(db,profile,[fid],time.time()+WEEK)
        elif result is True:
            await db.execute("DELETE FROM review WHERE profile=? AND fid=?",(profile,fid))
        else:
            await db.execute("UPDATE review SET checked=? WHERE profile=? AND fid=?",(checked,profile,fid))


async def restore(profile,uid):
    async with market.connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        rows = await db.execute_fetchall("""SELECT r.fid FROM recycling r JOIN favorites f ON f.id=r.fid
            WHERE profile=? AND ad_id=? AND expires>?""",(profile,uid,time.time()))
        if not rows:
            raise HTTPException(404,"Срок хранения истёк или лот уже восстановлен")
        key = (profile,rows[0][0])
        await db.execute("UPDATE membership SET disposition=0 WHERE profile=? AND fid=? AND disposition=3",key)
        await db.execute("DELETE FROM recycling WHERE profile=? AND fid=?",key)
        await db.commit()


def clean_files(opts,folder,uid):
    import market_archive
    import storage
    # Never recursively remove a directory containing user files.
    from pathlib import Path
    root = Path(opts.path)
    target = market_archive.lot_path(opts,folder,uid)
    if not target.exists():
        return
    storage.check_link(root)
    storage.check_link(target.parent)
    storage.check_link(target)
    manifest = storage.check_link(target/"Объявление.json")
    if not manifest.exists():
        return
    if not manifest.is_file() or str(json.loads(manifest.read_text("utf-8-sig")).get("ad_id")) != uid:
        raise ValueError("Архив не подтверждён для лота "+uid)
    images = storage.check_link(target/"Фото")
    if images.is_dir():
        for photo in images.iterdir():
            if photo.stem.isdecimal() and photo.suffix.lower() in (".jpg",".webp",".avif",".png",".gif"):
                if storage.check_link(photo).is_file():
                    photo.unlink()
        if not any(images.iterdir()):
            images.rmdir()
    for name in storage.CARDS - {manifest.name}:
        storage.check_link(target/name).unlink(missing_ok=True)
    manifest.unlink()
    if not any(target.iterdir()):
        target.rmdir()


async def maintain():
    import market_archive
    async with market_archive.lock, market.connect() as db:
        await db.execute("BEGIN IMMEDIATE")
        await reconsider(db)
        await db.commit()
        opts = await market_archive.settings(db)
        for _ in range(32):
            await db.execute("BEGIN IMMEDIATE")
            rows = await db.execute_fetchall("""SELECT r.profile,r.fid,f.ad_id,d.folder
                FROM recycling r JOIN membership m USING(profile,fid) JOIN favorites f ON f.id=r.fid
                LEFT JOIN archive_dirs d ON d.profile=r.profile
                WHERE expires<=? AND disposition=3 ORDER BY expires LIMIT 1""",(time.time(),))
            if not rows:
                break
            profile,fid,uid,folder = rows[0]
            if folder:
                await asyncio.to_thread(clean_files,opts,folder,uid)
            await db.execute("DELETE FROM membership WHERE profile=? AND fid=?",(profile,fid))
            await db.execute("DELETE FROM favorites WHERE id=? AND NOT EXISTS (SELECT 1 FROM membership WHERE fid=?)",(fid,fid))
            await db.commit()
