"""Local server owned by the desktop window. Run from the project root."""
import asyncio
import os
import socket
import threading

import uvicorn
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import app


async def run():
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))

    def wait_for_window():
        try:
            os.read(0, 1)
        finally:
            server.should_exit = True

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 18766))
        threading.Thread(target=wait_for_window, daemon=True).start()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started and not task.done():
            await asyncio.sleep(.05)
        if server.started:
            print("READY", flush=True)
        await task


if __name__ == "__main__":
    asyncio.run(run())
