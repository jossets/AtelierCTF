"""Relais TCP minimal : ``python -m atelier_agent.relay <hôte cible> <port cible> [port d'écoute]``.

Docker ne publie aucun port pour un conteneur relié seulement à un réseau ``internal`` (politique ``isolated``). Le relais
est un conteneur séparé, sans privilège, relié à la fois au réseau de l'étudiant et au réseau « edge » : son port est
publié sur l'hôte, et il ne sait joindre qu'une seule cible. Le challenge, lui, reste sans sortie.
"""
from __future__ import annotations

import asyncio
import sys

MAX_CONNECTIONS = 64
CONNECT_TIMEOUT = 10
BUF = 65536


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(BUF):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:  # noqa: BLE001
            pass


async def serve(target_host: str, target_port: int, listen_port: int) -> None:
    slots = asyncio.Semaphore(MAX_CONNECTIONS)

    async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        if slots.locked():
            client_w.close()
            return
        async with slots:
            try:
                up_r, up_w = await asyncio.wait_for(asyncio.open_connection(target_host, target_port),
                                                    CONNECT_TIMEOUT)
            except (OSError, asyncio.TimeoutError):
                client_w.close()
                return
            await asyncio.gather(_pipe(client_r, up_w), _pipe(up_r, client_w))

    server = await asyncio.start_server(handle, "0.0.0.0", listen_port)
    async with server:
        await server.serve_forever()


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    asyncio.run(serve(argv[0], int(argv[1]), int(argv[2]) if len(argv) == 3 else 10000))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
