from __future__ import annotations

import asyncio
import logging
import math
import random
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4


RIVAL_ASPECT = 199 / 440
RIVAL_MASK = Path(__file__).with_name("saloon-rival.mask").read_text().splitlines()


@dataclass(eq=False)
class Player:
    id: UUID
    name: str
    emit: Callable[..., None]
    queue: Ticket | None = None
    duel: Duel | None = None


@dataclass(eq=False)
class Ticket:
    player: Player
    joined: float
    scheduled: float
    deadline: float
    x: float
    z: float
    partner: Ticket | None = None
    timer: asyncio.TimerHandle | None = None


@dataclass(eq=False)
class Duel:
    players: tuple[Player, Player]
    id: UUID = field(default_factory=uuid4)
    flags: set = field(default_factory=set)
    first_shots: dict = field(default_factory=dict)
    targets: dict = field(default_factory=dict)
    started: float | None = None
    cue: str | None = None
    timer: asyncio.TimerHandle | None = None
    finished: bool = False

    def other(self, player):
        a, b = self.players
        return b if player is a else a


class Arena:
    def __init__(self, store, min_wait=30, max_wait=120, live_time=15):
        self.store = store
        self.min_wait = min_wait
        self.max_wait = max_wait
        self.live_time = live_time
        self.loop = asyncio.get_running_loop()
        self.open: dict[UUID, Ticket] = {}
        self.players = {}
        self.writes = set()

    def join(self, player):
        if player.queue or player.duel:
            return
        now = self.loop.time()
        ticket = Ticket(
            player, now, now + random.uniform(self.min_wait, self.max_wait),
            now + self.max_wait, x=random.uniform(-0.8, 0.8), z=-0.65,
        )
        player.queue = ticket
        player.emit("queued", position={"x": ticket.x, "z": ticket.z})
        self.schedule(ticket)

    def schedule(self, ticket):
        now = self.loop.time()
        earliest = max(now, ticket.joined + self.min_wait)
        for other in self.open.values():
            lower = max(earliest, other.joined + self.min_wait)
            upper = min(ticket.deadline, other.deadline)
            if lower > upper:
                continue
            self.open.pop(other.player.id)
            other.timer.cancel()
            # Keep the earlier player's draw when both windows allow it.
            when = other.scheduled if lower <= other.scheduled <= upper else random.uniform(lower, upper)
            ticket.partner, other.partner = other, ticket
            ticket.scheduled = other.scheduled = when
            ticket.timer = other.timer = self.loop.call_at(when, self.start, other, ticket)
            return
        self.open[ticket.player.id] = ticket
        ticket.timer = self.loop.call_at(ticket.deadline, self.expire, ticket)

    def expire(self, ticket):
        self.open.pop(ticket.player.id, None)
        ticket.player.queue = None
        ticket.player.emit("expired")

    def leave_queue(self, player):
        ticket = player.queue
        if not ticket:
            return
        player.queue = None
        self.open.pop(player.id, None)
        ticket.timer.cancel()
        if ticket.partner:
            other = ticket.partner
            other.partner = None
            self.schedule(other)

    def move(self, player, message):
        ticket = player.queue
        if not ticket:
            return
        x, z = message.get("x"), message.get("z")
        if all(type(n) in (float, int) and -1 <= n <= 1 for n in (x, z)):
            ticket.x, ticket.z = x, z

    def start(self, first, second):
        duel = Duel((first.player, second.player), started=self.loop.time(), cue=secrets.token_urlsafe(12))
        for viewer, rival in ((first, second), (second, first)):
            player = viewer.player
            player.queue = None
            player.duel = duel
            # The two cowboys face each other. Moving forward closes the distance
            # for both views. Coordinates are on a 3:2 plane at any screen size.
            depth = (viewer.z + rival.z) / 2
            height = 0.40 + 0.09 * depth
            width = height * RIVAL_ASPECT / 1.5
            center = 0.5 - 0.19 * rival.x - 0.15 * viewer.x
            target = dict(x=center - width / 2, y=0.83 + 0.06 * depth - height, w=width, h=height)
            duel.targets[player.id] = target
            player.emit("draw", round=str(duel.id), cue=duel.cue, target=target,
                        position={"x": viewer.x, "z": viewer.z}, opponent=rival.player.name)
        duel.timer = self.loop.call_later(self.live_time, self.finish, duel, None, "timeout", None)

    def shoot(self, player, message):
        duel = player.duel
        if not duel or duel.finished or message.get("round") != str(duel.id):
            return
        if duel.started is None or message.get("cue") != duel.cue:
            duel.flags.add((player.id, "invalid_draw_cue"))
            return
        target = duel.targets[player.id]
        x, y = message.get("x"), message.get("y")
        if not all(type(n) in (int, float) and 0 <= n <= 1 and math.isfinite(n) for n in (x, y)):
            return
        elapsed = round((self.loop.time() - duel.started) * 1000)
        duel.first_shots.setdefault(player.id, elapsed)
        if elapsed < 100:
            duel.flags.add((player.id, "reaction_under_100ms"))
        u = (x - target["x"]) / target["w"]
        v = (y - target["y"]) / target["h"]
        if 0 <= u < 1 and 0 <= v < 1:
            row = RIVAL_MASK[int(v * len(RIVAL_MASK))]
            if row[int(u * len(row))] == "X":
                self.finish(duel, player, "hit", elapsed)
                return
        player.emit("miss")

    def finish(self, duel, winner, reason, elapsed):
        if duel.finished:
            return
        duel.finished = True
        duel.timer.cancel()
        task = self.loop.create_task(self.save_result(duel, winner, reason, elapsed))
        self.writes.add(task)
        task.add_done_callback(self.writes.discard)

    async def save_result(self, duel, winner, reason, elapsed):
        saved = False
        for delay in (0, 0.25, 1):
            await asyncio.sleep(delay)
            try:
                await self.store.finish(duel, winner, reason, elapsed)
                saved = True
                break
            except Exception:
                logging.exception("Failed to save round %s", duel.id)
        for player in duel.players:
            player.duel = None
            player.emit("result", won=player is winner, winner=winner.name if winner else None,
                        opponent=duel.other(player).name, reason=reason, ms=elapsed, saved=saved)

    def disconnect(self, player):
        self.leave_queue(player)
        if player.duel:
            self.finish(player.duel, player.duel.other(player), "forfeit", None)
        self.players.pop(player.id, None)
