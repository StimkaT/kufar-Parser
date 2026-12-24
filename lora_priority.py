"""Shared scheduling hints, separate from passport content and fingerprints."""
import json
import time

def sync(db, cards, records, options, blocked):
    db.execute("CREATE TABLE IF NOT EXISTS lora_priority(uid TEXT PRIMARY KEY, tier INTEGER NOT NULL)")
    previous = dict(db.execute("SELECT uid,tier FROM lora_priority"))
    wanted = {}
    for uid, row in cards.items():
        if (uid in blocked or not row.get("canBuy", True) or not row.get("sources")
                or row.get("status") in ("sold","removed","expired","absent")):
            continue
        wanted[uid] = 1
        # A scheduling hint only. The UI remains authoritative for deal badges.
        d = records.get(uid) or {}
        def number(value):
            try:
                return float(value or 0)
            except (TypeError, ValueError):
                return 0
        price = number(d.get("purchase")) or number(row.get("price"))
        sale = number(d.get("forecast")) or number((row.get("estimate") or {}).get("median"))
        cost = sum(number(d.get(k)) for k in ("delivery","repair","promo"))
        cost += number(d.get("extra",options.get("cost")))
        gain = sale-price-cost
        if price>0 and gain>0 and gain>=number(options.get("profit",100)) and gain*100>=(price+cost)*number(options.get("roi")):
            for peer in row.get("peers",[])[:row.get("count",0)]:
                other = str(peer[0])
                if other not in blocked:
                    wanted.setdefault(other,2)
    if previous != wanted:
        db.executemany("DELETE FROM lora_priority WHERE uid=?",[(u,) for u in previous.keys()-wanted.keys()])
        db.executemany("INSERT OR REPLACE INTO lora_priority VALUES(?,?)",
                       [(u,t) for u,t in wanted.items() if previous.get(u)!=t])

class LengthQueue:
    def __init__(self):
        self.turn = 0
        self.window = set()

    def take(self, db, since, adapter, skip_reserve=False):
        now = time.time()
        has = db.execute("SELECT 1 FROM sqlite_master WHERE name='lora_priority'").fetchone()
        hints = "LEFT JOIN lora_priority p USING(uid)" if has else ""
        tier = "coalesce(p.tier,3)" if has else "3"
        import passport_reserve
        join,where,_=passport_reserve.query(db)
        rows = db.execute(f"""SELECT i.uid, i.created, r.due, {tier}, i.parsed IS NULL
            FROM ml_items i LEFT JOIN passport_source s USING(uid,fingerprint)
            LEFT JOIN parse_retry r USING(uid,fingerprint) {hints} {join}
            WHERE {where} AND (r.due IS NULL OR r.due<=?3)
            {"AND NOT EXISTS (SELECT 1 FROM lora_attempts a WHERE a.uid=i.uid AND a.fingerprint=i.fingerprint AND a.adapter=?2 AND a.attempts>=3)" if skip_reserve else ""}
            ORDER BY created DESC,i.uid""",(since,adapter,now)).fetchall()
        if not rows:
            return []
        def level(row):
            uid, created, due, rank, missing = row
            if rank==1 and missing and created>=now-900:
                return 0
            return rank
        rows.sort(key=level)
        window = rows[:40]
        retained = {r[0] for r in window} & self.window
        if not retained:
            self.window = {r[0] for r in window}
        chosen = window.copy()
        # Reserve a due retry and periodically admit the oldest remaining ID,
        # even when fresh offers continuously fill the entire working window.
        due = min((r for r in rows if r[2] is not None),key=lambda r:r[2],default=None)
        special = []
        if due:
            special.append(due)
        if self.turn%4==3:
            special.append(min(rows,key=lambda r:r[1]))
        self.turn += 1
        for r in special:
            if r not in chosen:
                chosen.append(r)
        keys = [r[0] for r in chosen]
        marks = ",".join("?" for _ in keys)
        data = {r[0]:r for r in db.execute(f"SELECT uid,body,fingerprint FROM ml_items WHERE uid IN ({marks})",keys)}
        def order(r):
            item=json.loads(data[r[0]][1])
            rank=level(r) if has else int(r[1]<now-900)
            return (rank, r[0] not in self.window, len(item["title"][:140])+len(item["text"][:1500]))
        ordered=sorted((r for r in chosen if r[0] in data),key=order)
        selected = ordered[:8]
        for r in special:
            if r in ordered and r not in selected:
                j=next(j for j in reversed(range(len(selected))) if selected[j] not in special)
                selected[j]=r
        selected.sort(key=lambda r: (0 if level(r)==0 else 1 if r in special else 2, order(r)))
        return [data[r[0]] for r in selected]
