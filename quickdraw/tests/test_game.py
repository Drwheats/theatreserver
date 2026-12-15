import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from game import Arena, Player


class ArenaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = AsyncMock()
        self.arena = Arena(self.store)
        self.events = {}

    def join(self, name):
        events = []
        player = Player(uuid4(), name, lambda kind, **data: events.append((kind, data)))
        self.events[player] = events
        self.arena.players[player.id] = player
        self.arena.join(player)
        return player

    async def asyncTearDown(self):
        for p in list(self.arena.players.values()):
            self.arena.disconnect(p)
        await asyncio.gather(*self.arena.writes)

    def test_compatible_draw_with_fresh_window_on_reentry(self):
        a, b = self.join("Ash"), self.join("Bee")
        for t in (a.queue, b.queue):
            self.assertLessEqual(t.joined + 30, t.scheduled)
            self.assertLessEqual(t.scheduled, t.joined + 120)
        self.assertIs(a.queue.timer, b.queue.timer)
        deadline = a.queue.deadline
        old_ticket = b.queue
        self.arena.leave_queue(b)
        self.assertIsNone(a.queue.partner)
        self.arena.join(b)
        self.assertIsNot(b.queue, old_ticket)
        self.assertIs(a.queue.partner, b.queue)
        self.assertEqual(deadline, a.queue.deadline)

    def test_late_arrival_cannot_extend_old_deadline(self):
        a = self.join("Ash")
        a.queue.deadline = self.arena.loop.time() + 8
        b = self.join("Bee")
        self.assertIsNone(b.queue.partner)
        c = self.join("Cal")
        self.assertIs(b.queue.partner, c.queue)
        a.queue.timer.cancel()
        self.arena.expire(a.queue)
        self.assertIsNone(a.queue)
        self.assertEqual(self.events[a][-1][0], "expired")

    def start_round(self):
        a, b = self.join("Ash"), self.join("Bee")
        a.queue.timer.cancel()
        self.arena.start(a.queue, b.queue)
        return a, b, a.duel

    async def test_first_hit_only_and_both_first_shots(self):
        a, b, duel = self.start_round()
        self.arena.shoot(b, {"round": str(duel.id)})
        self.assertIn((b.id, "invalid_draw_cue"), duel.flags)
        message = {"round": str(duel.id), "cue": duel.cue}
        self.arena.shoot(b, {**message, "x": 0, "y": 0})
        self.assertEqual(self.events[b][-1][0], "miss")
        for p in (a, b):
            t = duel.targets[p.id]
            self.arena.shoot(p, {**message, "x": t["x"] + t["w"] * .5, "y": t["y"] + t["h"] * .43})
        await asyncio.gather(*self.arena.writes)
        self.store.finish.assert_awaited_once()
        self.assertEqual(self.store.finish.await_args.args[:3], (duel, a, "hit"))
        self.assertEqual(set(duel.first_shots), {a.id, b.id})
        self.assertEqual(self.events[b][-1][1]["opponent"], "Ash")
        self.assertFalse(self.events[b][-1][1]["won"])

    async def test_queue_position_freezes_at_surprise_reveal(self):
        a, b = self.join("Ash"), self.join("Bee")
        self.arena.move(a, {"x": 0.8, "z": 0.25})
        self.arena.move(a, {"x": 2, "z": 0})
        self.arena.move(b, {"x": -0.5, "z": 0.75})
        a.queue.timer.cancel()
        self.arena.start(a.queue, b.queue)
        events = self.events[a]
        self.assertEqual([kind for kind, data in events], ["queued", "draw"])
        reveal = events[-1][1]
        self.assertEqual(reveal["opponent"], "Bee")
        self.assertEqual(reveal["position"], {"x": 0.8, "z": 0.25})
        target = reveal["target"]
        self.assertAlmostEqual(target["x"] + target["w"] / 2, .5 + .19 * .5 - .15 * .8)
        self.assertAlmostEqual(target["h"], .40 + .09 * .5)
        self.arena.move(a, {"x": -1, "z": -1})
        self.assertEqual(a.duel.targets[a.id], target)

    async def test_disconnect_and_timeout(self):
        a, b, duel = self.start_round()
        self.arena.disconnect(a)
        self.arena.disconnect(b)
        await asyncio.gather(*self.arena.writes)
        self.store.finish.assert_awaited_once_with(duel, b, "forfeit", None)
        a, b, duel = self.start_round()
        self.arena.finish(duel, None, "timeout", None)
        await asyncio.gather(*self.arena.writes)
        self.assertIsNone(self.events[a][-1][1]["winner"])
