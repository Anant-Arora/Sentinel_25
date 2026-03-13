import asyncio
import socket

import uvicorn

from server import app

async def main() -> None:
    ports = (8000, 8005)
    sockets: list[socket.socket] = []

    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
        sock.listen(128)
        sock.setblocking(False)
        sockets.append(sock)
        print(f"Listening on 0.0.0.0:{port}")

    config = uvicorn.Config(
        app=app,
        loop="asyncio",
        lifespan="on",
        ws_ping_interval=20,
        ws_ping_timeout=30,
        timeout_keep_alive=65,
    )
    server = uvicorn.Server(config)
    await server.serve(sockets=sockets)


if __name__ == "__main__":
    asyncio.run(main())
