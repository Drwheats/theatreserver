import hashlib
import secrets
from pathlib import Path
from uuid import uuid4

import asyncpg


def digest(token):
    return hashlib.sha256(token.encode()).digest()


class Store:
    def __init__(self, pool):
        self.pool = pool

    @classmethod
    async def open(cls, url):
        pool = await asyncpg.create_pool(url, min_size=1, max_size=12, command_timeout=10)
        await pool.execute(Path(__file__).with_name("schema.sql").read_text())
        return cls(pool)

    async def identify(self, token):
        if not token or len(token) != 43:
            return None
        return await self.pool.fetchrow("SELECT id, name FROM players WHERE token_hash=$1", digest(token))

    async def create(self, name):
        token = secrets.token_urlsafe(32)
        player = await self.pool.fetchrow(
            "INSERT INTO players(id,name,token_hash) VALUES($1,$2,$3) RETURNING id,name",
            uuid4(), name, digest(token),
        )
        return player, token

    async def leaderboard(self):
        rows = await self.pool.fetch("""
            SELECT name, wins, kills, deaths, assists,
                   round(shot_ms_total::numeric / nullif(shot_count,0))::int AS avg_ms
            FROM players WHERE wins > 0 OR deaths > 0
            ORDER BY wins DESC, kills DESC, name, id LIMIT 50
        """)
        return [dict(row) for row in rows]

    async def finish(self, duel, winner, reason, elapsed):
        first, second = duel.players
        async with self.pool.acquire() as db, db.transaction():
            inserted = await db.fetchval("""
                INSERT INTO rounds(id,player_a,player_b,winner,reason,shot_ms)
                VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(id) DO NOTHING RETURNING id
            """, duel.id, first.id, second.id, winner.id if winner else None, reason, elapsed)
            if not inserted:
                return
            if winner:
                loser = duel.other(winner)
                await db.execute("""
                    UPDATE players SET wins=wins+1, kills=kills+$2 WHERE id=$1
                """, winner.id, int(reason == 'hit'))
                await db.execute("UPDATE players SET deaths=deaths+1 WHERE id=$1", loser.id)
            await db.executemany(
                "UPDATE players SET shot_ms_total=shot_ms_total+$2, shot_count=shot_count+1 WHERE id=$1",
                list(duel.first_shots.items()),
            )
            await db.executemany(
                "INSERT INTO anti_cheat_flags VALUES ($1,$2,$3)",
                [(duel.id, player_id, flag) for player_id, flag in duel.flags],
            )
