"""Versioned, evidence-checked fallback passports for the current LoRA queue."""
import json,re,time
import ai_scope
import ml_core as ml
from passport_validation import validated
from lora_retry import strict_object

REVISION=1

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS passport_reserve(
        uid TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, adapter TEXT NOT NULL,
        model TEXT NOT NULL, revision INTEGER NOT NULL, saved REAL NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS reserve_removed AFTER DELETE ON ml_items
        BEGIN DELETE FROM passport_reserve WHERE uid=OLD.uid; END""")

def clean(row,raw,limit=1500):
    if not isinstance(raw,str) or not strict_object(raw):return {}
    source=row['title'][:140]+'\n'+row['text'][:limit]
    facts=validated(source,raw)
    for k in list(facts):
        if k.casefold() in ('мощность','давление','объём','объем','напряжение','вес','озу') and not re.search(r'\d',facts[k]):
            del facts[k]
    return facts if any(k.casefold()!='класс' for k in facts) else {}

def mark(db,uid,h,adapter,model):
    db.execute('INSERT OR REPLACE INTO passport_reserve VALUES(?,?,?,?,?,?)',
               (uid,h,adapter,model,REVISION,time.time()))
    db.execute('DELETE FROM parse_retry WHERE uid=? AND fingerprint=?',(uid,h))

def migrate(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ml_config'").fetchone():return
    adapter=ml.setting(db,'training_adapter','')
    if not adapter:return
    db.execute("""DELETE FROM parse_retry WHERE reason IN ('lora_fallback','lora_exhausted')
        AND NOT EXISTS(SELECT 1 FROM ml_items i WHERE i.uid=parse_retry.uid
                       AND i.fingerprint=parse_retry.fingerprint)""")
    rows=db.execute("""SELECT i.uid,i.fingerprint,i.body,i.parsed,s.version
        FROM ml_items i JOIN parse_retry r USING(uid,fingerprint)
        LEFT JOIN passport_source s USING(uid,fingerprint)
        WHERE r.reason IN ('lora_fallback','lora_exhausted')
        OR (r.reason='lora_timeout' AND s.version='qwen3:4b' AND i.parsed IS NOT NULL)""").fetchall()
    for uid,h,body,raw,model in rows:
        facts=clean(json.loads(body),raw) if model=='qwen3:4b' else {}
        if facts:
            if facts!=json.loads(raw):
                db.execute('UPDATE ml_items SET parsed=?,result=NULL WHERE uid=? AND fingerprint=?',(ml.pack(facts),uid,h))
            mark(db,uid,h,adapter,model)
        else:
            db.execute("DELETE FROM parse_retry WHERE uid=? AND reason IN ('lora_fallback','lora_exhausted')",(uid,))

def request(db,uid):
    adapter=ml.setting(db,'training_adapter','')
    row=db.execute('SELECT fingerprint FROM ml_items WHERE uid=?',(uid,)).fetchone()
    if not row or not adapter or not ml.config(db)['enabled']:raise ValueError()
    import parse_queue
    parse_queue.init(db)
    mark(db,uid,row[0],adapter,'')
    db.execute('DELETE FROM lora_attempts WHERE uid=?',(uid,))

# Shared by the scheduler, API and worker. ?1 = cutoff, ?2 = selected adapter.
def query(db):
    exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='passport_reserve'").fetchone()
    join='LEFT JOIN passport_reserve f USING(uid,fingerprint)' if exists else ''
    manual="(f.model='' AND f.adapter=?2)" if exists else '0'
    accepted=f"(f.adapter=?2 AND f.revision={REVISION} AND f.model=s.version AND f.model!='' AND i.parsed IS NOT NULL)" if exists else '0'
    where=f"""({manual} OR (i.created>=?1 AND (i.parsed IS NULL OR s.version IS NOT ?2)
              AND NOT coalesce({accepted},0)))"""
    scope=ai_scope.clause(db)
    where=f"({where}) AND {scope}"
    accepted=f"({accepted}) AND {scope}"
    return join,where,accepted

def counts(db,since,adapter):
    join,where,accepted=query(db)
    n,done=db.execute(f"""SELECT count(*) FILTER(WHERE {where}),
        count(*) FILTER(WHERE i.created>=?1 AND {accepted})
        FROM ml_items i LEFT JOIN passport_source s USING(uid,fingerprint) {join}""",(since,adapter)).fetchone()
    return dict(remaining=n,reserve=done)
