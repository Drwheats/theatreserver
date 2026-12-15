import asyncio
import contextlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
from aiohttp import WSMsgType, web

from game import Arena, Player
from storage import Store

DIST = Path(os.environ.get("STATIC_DIR", Path(__file__).resolve().parents[1] / "frontend/dist"))
STORE = web.AppKey("store", Store)
ARENA = web.AppKey("arena", Arena)
SOCKETS = web.AppKey("sockets", set)
COOKIE = "quickdraw_player"


def origin_check(request):
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        raise web.HTTPForbidden(text="Please open the game in its own tab.")


async def profile(request):
    player = await request.app[STORE].identify(request.cookies.get(COOKIE))
    return web.json_response({"name": player["name"] if player else None})


async def register(request):
    origin_check(request)
    player = await request.app[STORE].identify(request.cookies.get(COOKIE))
    if player:
        return web.json_response({"name": player["name"]})
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        raise web.HTTPBadRequest(text="Enter a player name.")
    name = body.get("name") if isinstance(body, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{2,18}", name):
        raise web.HTTPBadRequest(text="Use 2–18 letters, numbers, hyphens or underscores.")
    try:
        player, token = await request.app[STORE].create(name)
    except asyncpg.UniqueViolationError:
        raise web.HTTPConflict(text="That name is taken. Try another.")
    response = web.json_response({"name": player["name"]})
    response.set_cookie(COOKIE, token, httponly=True, samesite="Strict", path="/",
                        secure=request.secure or os.getenv("SECURE_COOKIE") == "1", max_age=31536000)
    return response


async def leaderboard(request):
    return web.json_response({"players": await request.app[STORE].leaderboard()})


async def socket(request):
    origin_check(request)
    account = await request.app[STORE].identify(request.cookies.get(COOKIE))
    if not account:
        raise web.HTTPUnauthorized()
    arena = request.app[ARENA]
    ws = web.WebSocketResponse(heartbeat=15, max_msg_size=2048, compress=False)
    await ws.prepare(request)
    if account["id"] in arena.players:
        await ws.send_json({"type": "error", "message": "This player is already in the arena in another tab."})
        await ws.close()
        return ws

    outgoing = asyncio.Queue(maxsize=32)

    def emit(kind, **data):
        if not ws.closed and not outgoing.full():
            outgoing.put_nowait({"type": kind, **data})

    async def write():
        while True:
            await ws.send_json(await outgoing.get())

    player = Player(account["id"], account["name"], emit)
    arena.players[player.id] = player
    request.app[SOCKETS].add(ws)
    writer = asyncio.create_task(write())
    try:
        arena.join(player)
        recent = arena.loop.time()
        messages = 0
        async for frame in ws:
            if frame.type != WSMsgType.TEXT:
                break
            if arena.loop.time() - recent >= 1:
                recent, messages = arena.loop.time(), 0
            messages += 1
            if messages > 30:
                if player.duel:
                    player.duel.flags.add((player.id, "message_rate"))
                await ws.close(code=1008, message=b"Too many messages.")
                break
            try:
                data = json.loads(frame.data)
            except (ValueError, RecursionError):
                break
            if not isinstance(data, dict):
                break
            if data.get("type") == "shoot":
                arena.shoot(player, data)
            elif data.get("type") == "move":
                arena.move(player, data)
            elif data.get("type") == "leave":
                break
    finally:
        arena.disconnect(player)
        request.app[SOCKETS].discard(ws)
        writer.cancel()
        with contextlib.suppress(asyncio.CancelledError, ConnectionError):
            await writer
        await ws.close()
    return ws


async def index(request):
    return web.FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})


async def shutdown(app):
    await asyncio.gather(*(ws.close(code=1001) for ws in tuple(app[SOCKETS])))


async def services(app):
    app[STORE] = await Store.open(os.environ["DATABASE_URL"])
    app[ARENA] = Arena(app[STORE])
    app[SOCKETS] = set()
    yield
    if app[ARENA].writes:
        await asyncio.gather(*app[ARENA].writes)
    await app[STORE].pool.close()


def application():
    app = web.Application(client_max_size=2048)
    app.cleanup_ctx.append(services)
    app.on_shutdown.append(shutdown)
    app.add_routes([web.get("/api/player", profile), web.post("/api/player", register),
                    web.get("/api/leaderboard", leaderboard), web.get("/ws", socket)])
    if DIST.joinpath("index.html").is_file():
        app.router.add_get("/", index)
        app.router.add_static("/assets/", DIST / "assets")
        app.router.add_static("/art/", DIST / "art")
    return app


if __name__ == "__main__":
    web.run_app(application(), host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8080")))
