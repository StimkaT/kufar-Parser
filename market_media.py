"""Archive size accounting. No age or quota eviction."""
_sizes = {}

def usage(path):
    return (path.stat().st_size if path.exists() else 0) + _sizes.get(path, 0)


def measure(path, root):
    size = 0
    if root.is_dir():
        for f in root.rglob("*"):
            try:
                if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(root):
                    size += f.stat().st_size
            except OSError:
                continue
    _sizes[path] = size


def maintain(path, opts, limit, now):
    from pathlib import Path
    measure(path, Path(opts.path).resolve())


async def sweep():
    import asyncio
    import market
    import market_archive
    async with market.connect() as db:
        opts = await market_archive.settings(db)
    async with market_archive.lock:
        await asyncio.to_thread(maintain,market.PATH,opts,None,None)
