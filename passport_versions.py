"""Background migration with one reversible snapshot per model change."""
import time
import ml_core as ml
import passport_reserve as reserve

def init(db):
    reserve.init(db)
    db.execute("""CREATE TABLE IF NOT EXISTS passport_source(
        uid TEXT PRIMARY KEY,fingerprint TEXT,version TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS passport_backup(
        uid TEXT PRIMARY KEY,fingerprint TEXT,version TEXT,parsed TEXT,result TEXT)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS passport_new AFTER INSERT ON ml_items
        BEGIN DELETE FROM passport_source WHERE uid=NEW.uid; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS passport_removed AFTER DELETE ON ml_items
        BEGIN
        DELETE FROM passport_source WHERE uid=OLD.uid;
        DELETE FROM passport_backup WHERE uid=OLD.uid;
        END""")
    db.execute("""INSERT OR IGNORE INTO passport_source
        SELECT uid,fingerprint,'legacy' FROM ml_items WHERE parsed IS NOT NULL""")

def switch(db,rollback):
    init(db)
    db.execute('CREATE TEMP TABLE IF NOT EXISTS snapshot AS SELECT * FROM passport_backup LIMIT 0')
    db.execute('DELETE FROM temp.snapshot')
    db.execute("""INSERT INTO temp.snapshot SELECT i.uid,i.fingerprint,
        coalesce(s.version,'legacy'),i.parsed,i.result FROM ml_items i
        LEFT JOIN passport_source s USING(uid,fingerprint)""")
    if rollback and ml.setting(db,'passport_snapshot_ready',False):
        db.execute("""UPDATE ml_items AS i SET (parsed,result)=(
            SELECT b.parsed,b.result FROM passport_backup b
            WHERE i.uid=b.uid AND i.fingerprint=b.fingerprint)""")
        db.execute('DELETE FROM passport_source')
        db.execute("""INSERT INTO passport_source SELECT uid,fingerprint,version
            FROM passport_backup JOIN ml_items USING(uid,fingerprint)
            WHERE passport_backup.parsed IS NOT NULL""")
    db.execute('DELETE FROM passport_backup')
    db.execute('INSERT INTO passport_backup SELECT * FROM temp.snapshot')
    db.execute('DELETE FROM temp.snapshot')
    ml.put(db,'passport_snapshot_ready',True)
    ml.put(db,'revision',time.time())

def pending(db,since,version,limit=8):
    join,where,_=reserve.query(db)
    return db.execute(f"""SELECT i.uid,i.body,i.fingerprint FROM ml_items i
        LEFT JOIN passport_source s USING(uid,fingerprint)
        LEFT JOIN parse_retry r USING(uid,fingerprint) {join}
        WHERE {where} AND (r.due IS NULL OR r.due<=?3)
        ORDER BY parsed IS NULL DESC,created DESC,i.uid LIMIT ?""",
        (since,version,time.time(),limit)).fetchall()

def record(db,uid,h,version):
    db.execute('DELETE FROM passport_reserve WHERE uid=?',(uid,))
    db.execute('INSERT OR REPLACE INTO passport_source VALUES(?,?,?)',(uid,h,version))

def snapshot(db,uid):
    # Price-only refreshes may update the fingerprint without changing the passport.
    return db.execute("""SELECT i.parsed,s.version,f.adapter,f.model,f.saved
        FROM ml_items i LEFT JOIN passport_source s USING(uid,fingerprint)
        LEFT JOIN passport_reserve f USING(uid,fingerprint)
        WHERE i.uid=?""",(uid,)).fetchone()


def save(db,uid,h,version,parsed,*,fallback=None,input_row=None,expected=None):
    db.execute('BEGIN IMMEDIATE')
    with db:
        if ml.setting(db,'training_adapter','')!=version or not ml.config(db)['enabled']:return False
        if expected is not None and snapshot(db,uid)!=tuple(expected):return False
        if input_row is not None:
            current=db.execute('SELECT fingerprint,body,parsed FROM ml_items WHERE uid=?',(uid,)).fetchone()
            if not current:return False
            if current[0]!=h:
                row=ml.json.loads(current[1])
                if ml.passport_input(row,version)!=ml.passport_input(input_row,version):return False
                if current[2] and db.execute('SELECT 1 FROM passport_source WHERE uid=? AND fingerprint=? AND version=?',
                                             (uid,current[0],version)).fetchone():return False
                h=current[0]
                parsed=ml.reclassify(row,parsed,version)
        if fallback:
            body=db.execute('SELECT body FROM ml_items WHERE uid=? AND fingerprint=?',(uid,h)).fetchone()
            if not body:return False
            parsed=reserve.clean(ml.json.loads(body[0]),ml.pack(parsed))
            if not parsed:return False
        changed=db.execute('UPDATE ml_items SET parsed=?,result=NULL WHERE uid=? AND fingerprint=?',
            (ml.pack(parsed),uid,h)).rowcount
        if changed:
            record(db,uid,h,fallback or version)
            if fallback:
                reserve.mark(db,uid,h,version,fallback)
            else:
                db.execute('DELETE FROM parse_retry WHERE uid=? AND fingerprint=?',(uid,h))
        return bool(changed)
