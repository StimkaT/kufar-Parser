from pathlib import Path
import aiosqlite

class Database:
    def __init__(self, path: str):
        self.path = Path(path)
        self.connection: aiosqlite.Connection | None = None

    async def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = await aiosqlite.connect(self.path)
        await self.connection.execute("CREATE TABLE IF NOT EXISTS seen_ads (ad_id TEXT PRIMARY KEY, status TEXT NOT NULL, seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        await self.connection.execute("CREATE TABLE IF NOT EXISTS price_history (category TEXT NOT NULL, price_byn REAL NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        await self.connection.execute("""CREATE TABLE IF NOT EXISTS filter_alerts (
            profile TEXT NOT NULL, ad_id TEXT NOT NULL, cents INTEGER NOT NULL,
            PRIMARY KEY(profile, ad_id))""")
        await self.connection.commit()

    async def claim_alert(self, profile, ad_id, price):
        cursor = await self.connection.execute("""
            INSERT INTO filter_alerts(profile, ad_id, cents) VALUES (?, ?, ?)
            ON CONFLICT(profile, ad_id) DO UPDATE SET cents=excluded.cents
            WHERE excluded.cents * 100 < filter_alerts.cents * 85
        """, (profile, ad_id, round(price * 100)))
        await self.connection.commit()
        return cursor.rowcount == 1

    async def has_seen(self, ad_id: str) -> bool:
        cursor = await self.connection.execute("SELECT 1 FROM seen_ads WHERE ad_id = ?", (ad_id,))
        return await cursor.fetchone() is not None

    async def mark_seen(self, ad_id: str, status: str):
        await self.connection.execute("INSERT OR IGNORE INTO seen_ads(ad_id, status) VALUES (?, ?)", (ad_id, status))
        await self.connection.commit()

    async def record_price(self, category: str, price: float):
        await self.connection.execute("INSERT INTO price_history(category, price_byn) VALUES (?, ?)", (category, price))
        await self.connection.commit()

    async def close(self):
        if self.connection:
            await self.connection.close()

