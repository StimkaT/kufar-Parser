"""Persistent per-ad cooldown. No raw model output or listing text in diagnostics."""
import time
import ai_scope
import httpx
import passport_versions as versions

def init(db):
    versions.init(db)
    db.execute("""CREATE TABLE IF NOT EXISTS parse_retry(
        uid TEXT PRIMARY KEY, fingerprint TEXT, failures INTEGER,
        reason TEXT, due REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS lora_attempts(
        uid TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, adapter TEXT NOT NULL,
        attempts INTEGER NOT NULL CHECK(attempts BETWEEN 1 AND 3))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS lora_attempts_removed AFTER DELETE ON ml_items
        BEGIN DELETE FROM lora_attempts WHERE uid=OLD.uid; END""")
    versions.reserve.migrate(db)

def pending(db, since, limit):
    return db.execute(f"""SELECT i.uid,body,i.fingerprint FROM ml_items i
        LEFT JOIN parse_retry r ON i.uid=r.uid AND i.fingerprint=r.fingerprint
        WHERE {ai_scope.clause(db)} AND parsed IS NULL AND created>=? AND (r.due IS NULL OR r.due<=?)
        ORDER BY r.due IS NULL DESC,created DESC,json_extract(body,'$.posted') DESC LIMIT ?""",
        (since,time.time(),limit)).fetchall()

def attempt(db,uid,h,row,model,options,available,extract,pack,enabled,adapter=''):
    attempts=[(model,0,1.12),(model,0.25,1.15)]
    if model=='qwen3:4b' and 'qwen3:1.7b' in available:
        attempts.append(('qwen3:1.7b',0.15,1.15))
    for name,temp,penalty in attempts:
        if not enabled() or not ai_scope.allowed(db,uid):return 'paused'
        try:
            result=extract(row,name,dict(options,temperature=temp,repeat_penalty=penalty,seed=42))
            if adapter:
                result=versions.reserve.clean(row,pack(result))
                if not result:raise ValueError('empty reserve')
        except httpx.HTTPStatusError as exc:
            code=exc.response.status_code
            if code in (401,403,404,429,502,503,504):raise
            reason='repeat_limit' if 'token repeat limit' in exc.response.text else 'HTTP '+str(code)
        except (ValueError,KeyError,TypeError):
            reason='invalid_json'
        except httpx.ReadTimeout:
            reason='timeout'
        else:
            with db:
                if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
                if not enabled():return 'paused'
                changed=db.execute('UPDATE ml_items SET parsed=? WHERE uid=? AND fingerprint=? AND parsed IS NULL',
                    (pack(result),uid,h)).rowcount
                if changed:
                    versions.record(db,uid,h,name)
                    if adapter:versions.reserve.mark(db,uid,h,adapter,name)
                db.execute('DELETE FROM parse_retry WHERE uid=? AND fingerprint=?',(uid,h))
            return name if changed else 'stale'
    with db:
        db.execute("""INSERT INTO parse_retry VALUES(?,?,1,?,?)
            ON CONFLICT(uid) DO UPDATE SET fingerprint=excluded.fingerprint,
            failures=CASE WHEN fingerprint=excluded.fingerprint THEN failures+1 ELSE 1 END,
            reason=excluded.reason,due=excluded.due""",(uid,h,reason,time.time()+3600))
    return 'deferred'

class Progress:
    def __init__(self):
        self.start=time.monotonic()
        self.done=self.fallback=self.errors=0

    def report(self,db,since):
        total,held=db.execute(f"""SELECT count(*),coalesce(sum(r.due>?),0)
            FROM ml_items i LEFT JOIN parse_retry r ON i.uid=r.uid AND i.fingerprint=r.fingerprint
            WHERE {ai_scope.clause(db)} AND parsed IS NULL AND created>=?""",(time.time(),since)).fetchone()
        rate=3600*self.done/max(1,time.monotonic()-self.start)
        msg=f'Осталось {total} · отложено {held} · ошибок {self.errors} · резерв {self.fallback}'
        if self.done>=3:
            msg+=f' · {rate:.1f} лотов/ч · примерно {(total-held)/rate:.1f} ч без отложенных'
        return msg
