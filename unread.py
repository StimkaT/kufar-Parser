"""One record per profile/listing. Acknowledgements refer to a rendered snapshot."""
import json
from collections import defaultdict

from fastapi import APIRouter
from pydantic import BaseModel

import market

router = APIRouter()


async def init(db):
    await db.executescript("""
    CREATE TABLE IF NOT EXISTS feed_scans(
        profile TEXT PRIMARY KEY, session TEXT NOT NULL, stamp TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS unread_lots(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, uid TEXT NOT NULL,
        pending INTEGER NOT NULL DEFAULT 1, card TEXT, UNIQUE(profile,uid));
    CREATE INDEX IF NOT EXISTS unread_pending ON unread_lots(profile) WHERE pending=1;
    CREATE TRIGGER IF NOT EXISTS unread_new AFTER INSERT ON membership BEGIN
        INSERT OR IGNORE INTO unread_lots(profile,uid)
            SELECT NEW.profile,ad_id FROM favorites WHERE id=NEW.fid;
    END;
    CREATE TRIGGER IF NOT EXISTS unread_removed AFTER UPDATE OF disposition ON membership
    WHEN NEW.disposition!=0 BEGIN
        UPDATE unread_lots SET pending=0 WHERE profile=NEW.profile
            AND uid=(SELECT ad_id FROM favorites WHERE id=NEW.fid);
    END;
    CREATE TRIGGER IF NOT EXISTS unread_deleted BEFORE DELETE ON membership BEGIN
        DELETE FROM unread_lots WHERE profile=OLD.profile
            AND uid=(SELECT ad_id FROM favorites WHERE id=OLD.fid);
    END;
    """)


async def record(profile, cards):
    if not profile or profile=="test" or profile.startswith("mkt_"):
        return
    async with market.connect() as db:
        await db.executemany("""INSERT INTO unread_lots(profile,uid,card) VALUES(?,?,?)
            ON CONFLICT(profile,uid) DO UPDATE SET card=excluded.card""",
            [(profile,str(c["ad_id"]),json.dumps(c,ensure_ascii=False)) for c in cards])
        await db.commit()


def session_key(state, query):
    return json.dumps([state.get("started_at"), state.get("reset_at"), query],
                      sort_keys=True, ensure_ascii=False)


async def previous(profile, session):
    async with market.connect() as db:
        rows = await db.execute_fetchall(
            "SELECT stamp FROM feed_scans WHERE profile=? AND session=?", (profile, session))
    return rows[0][0] if rows else None


async def checkpoint(profile, session, stamp):
    async with market.connect() as db:
        await db.execute("INSERT OR REPLACE INTO feed_scans VALUES(?,?,?)",
                         (profile, session, stamp.isoformat()))
        await db.commit()


async def restore(all_cards=False):
    async with market.connect() as db:
        sql = "SELECT profile,card FROM unread_lots WHERE card IS NOT NULL"
        rows = await db.execute_fetchall(sql if all_cards else sql + " AND pending=1")
    saved = defaultdict(list)
    for profile, card in rows:
        saved[profile].append(json.loads(card))
    return saved


async def reset(profile, deleted=False, restarting=False):
    if not profile or profile=="test" or profile.startswith("mkt_"):
        return
    async with market.connect() as db:
        await db.execute("DELETE FROM feed_scans WHERE profile=?", (profile,))
        if restarting:
            await db.execute("UPDATE unread_lots SET card=NULL WHERE profile=? AND pending=0", (profile,))
            await db.execute("DELETE FROM unread_lots WHERE profile=? AND pending=1", (profile,))
        elif deleted:
            await db.execute("DELETE FROM unread_lots WHERE profile=?", (profile,))
        else:
            await db.execute("UPDATE unread_lots SET pending=0,card=NULL WHERE profile=?", (profile,))
        await db.commit()


async def snapshot():
    async with market.connect() as db:
        if await db.execute_fetchall("SELECT 1 FROM sqlite_master WHERE type='table' AND name='watches'"):
            await market.register_trade(db)
            rows = await db.execute_fetchall("""SELECT u.profile,u.uid,u.seq FROM unread_lots u
                LEFT JOIN favorites f ON f.ad_id=u.uid LEFT JOIN watches w ON w.fid=f.id
                WHERE u.pending=1 AND buy_trade(u.profile,coalesce(u.card,f.snapshot),w.details,w.summary)""")
        else:
            import resale_zone as zone
            saved=await db.execute_fetchall("SELECT profile,uid,seq,card FROM unread_lots WHERE pending=1")
            rules=zone.rules()
            rows=[(k,u,s) for k,u,s,raw in saved if not zone.applies(k) or zone.matches_purchase(rules.get(k,{}),json.loads(raw or '{}'))]
    pending = defaultdict(dict)
    for profile, uid, seq in rows:
        pending[profile][uid] = seq
    return pending


def badges(pending, layout, profile, feed, states):
    def combined(ids):
        return len({uid for key in ids for uid in pending.get(key, {})})

    ack = []
    if not layout.favorites:
        if layout.selected >= 0:
            keys = layout.groups[layout.selected]
        else:
            keys = [profile]
        for key in keys:
            if key not in pending:
                continue
            if key.startswith("mkt_"):
                if not feed or layout.market_tab in (6,7):
                    continue
                cards = feed["ads"]
            else:
                cards = states.get(key,{}).get("ads",[])
            lookup = pending[key]
            ack.extend(lookup[str(c["ad_id"])] for c in cards if str(c["ad_id"]) in lookup)
    return dict(filters={key:len(ids) for key,ids in pending.items()},
                folders=[combined(g) for g in layout.groups],
                market=combined(layout.market_ids), ack=ack)


class Viewed(BaseModel):
    ids: list[int]


@router.post("/api/viewed")
async def viewed(request: Viewed):
    if request.ids:
        async with market.connect() as db:
            await db.executemany("UPDATE unread_lots SET pending=0 WHERE seq=? AND pending=1",
                                 [(seq,) for seq in request.ids])
            await db.commit()
    return {"ok":True}
