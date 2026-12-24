"""Fill gaps in existing analytics records without adding price observations."""
import asyncio
import json
import httpx
import market
import market_archive as archive
import lot_tracking


async def run():
    recovered = written = queued = 0
    async with market.connect() as db, httpx.AsyncClient(timeout=15,follow_redirects=True) as client:
        opts = await archive.settings(db)
        rows = await db.execute_fetchall("""SELECT f.id,f.ad_id,w.details FROM favorites f
            JOIN watches w ON f.id=w.fid WHERE EXISTS
            (SELECT 1 FROM membership WHERE fid=f.id)""")
        for fid,uid,raw in rows:
            if not json.loads(raw).get("params"):
                status,item = await lot_tracking.fetch(client,uid)
                await asyncio.sleep(.6)
                values = lot_tracking.specifications(item)
                if values:
                    await db.execute("BEGIN IMMEDIATE")
                    current = await db.execute_fetchall("SELECT details FROM watches WHERE fid=?",(fid,))
                    if current and not json.loads(current[0][0]).get("params"):
                        details = json.loads(current[0][0])
                        details["params"] = list(values.items())
                        await db.execute("UPDATE watches SET details=? WHERE fid=?",(json.dumps(details),fid))
                        await db.execute("""UPDATE revisions SET rev=rev+1 WHERE profile IN
                            (SELECT profile FROM membership WHERE fid=?)""",(fid,))
                        recovered += 1
                    await db.commit()
            if not opts.specs:
                continue
            dirs = await db.execute_fetchall("""SELECT m.profile,d.folder,w.details FROM membership m
                LEFT JOIN archive_dirs d ON m.profile=d.profile JOIN watches w ON w.fid=m.fid
                WHERE m.fid=?""",(fid,))
            for profile,folder,saved in dirs:
                params = json.loads(saved).get("params")
                if not params:
                    continue
                target = archive.lot_path(opts,folder,uid) if folder else None
                if target and target.is_dir():
                    archive.save_specs(target,params)
                    written += 1
                else:
                    await db.execute("INSERT OR REPLACE INTO archive_queue VALUES(?,?,hex(randomblob(12)))",
                                     (profile,fid))
                    await db.commit()
                    queued += 1
    return dict(recovered=recovered,written=written,queued=queued)


if __name__ == "__main__":
    import app  # Apply the configured database locations.
    print(asyncio.run(run()))
