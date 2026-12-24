"""First install only. Existing destinations are never overwritten."""
from pathlib import Path
import sqlite3

def clone():
    root = Path(__file__).resolve().parent
    for name in ('favorites','market','kufar','comments','traffic'):
        old = root.parent / 'data' / (name+'.sqlite3')
        new = root / 'data' / old.name
        if not old.exists() or new.exists():
            continue
        with sqlite3.connect(old.as_uri()+'?mode=ro', uri=True) as src, sqlite3.connect(new) as dst:
            src.backup(dst,pages=256)
            if name=='market':
                dst.execute("UPDATE archive_config SET options=json_set(options,'$.path',?)",(str(root/'Archive'),))
                print('members',dst.execute('SELECT disposition,count(*) FROM membership GROUP BY disposition').fetchall())
            if name in ('market','favorites'):
                print('listings',dst.execute('SELECT count(*) FROM favorites').fetchone()[0])
            assert dst.execute('PRAGMA quick_check').fetchone()[0]=='ok'
            print(name,'OK')

if __name__=='__main__':
    clone()
