# Quickdraw

A self-hosted React arcade game for two human players. Follow the signpost or click the saloon doors on Main Street. Sign the guest register to queue. Use the arrow keys or drag to move while waiting, then click the rival who appears at the bell. Both players see the winner, opponent, winning reaction time and current leaderboard.

## Run on your server

With Docker and Docker Compose installed, run these commands from the repository root. The setup command generates a database password in a private game-specific environment file on the first run. Keep that file with the database volume for subsequent launches.

```sh
cd quickdraw
test -e .env || (umask 077 && echo "POSTGRES_PASSWORD=$(openssl rand -hex 32)" > .env)
docker compose up --build -d
```

Open <http://localhost:8080>. To try a duel with one computer, open a regular browser window and a private window, pick two names, and join both within 90 seconds of each other. Each player owns their name through a persistent HTTP-only browser cookie. Clearing that cookie loses access to that name.

For internet play, point a domain's HTTPS reverse proxy at port 8080, forward the original Host header, and enable WebSocket upgrades on `/ws`. Set `SECURE_COOKIE=1` in `quickdraw/.env` and run `docker compose up -d` after enabling HTTPS. Set `GAME_PORT` to change the published port. PostgreSQL is on the private Compose network and saves data in the `game-data` volume.

## Matchmaking and scoring

- Each entry draws a random start time 30–120 seconds from joining. The server reserves a compatible opponent and keeps the earlier player's draw if it fits both windows. Otherwise it draws a shared time in the overlap. Matches use the first compatible available entry.
- If a player leaves the queue, their partner becomes available again with the original deadline. Rejoining gets a fresh draw. An unmatched player exits after 120 seconds and can queue again.
- Queued players can strafe and step forward or back. At the shared draw time, the server freezes their positions and sends each player a single reveal containing the opposing cowboy and hit area. The client plays a short chime at the reveal. The first valid hit **received by the server** wins. The server checks the current round, draw cue, coordinates and the opposing sprite's silhouette. A miss allows another click. An inactive round draws after 15 seconds. Disconnecting during a duel forfeits.
- PostgreSQL records each round and updates both players in one transaction. A hit gives the winner a win and a kill, and the loser a death. A forfeit gives the winner a win and the loser a death. Assists stay at zero in this solo format. Draws have no winner.
- Average shot time measures the server interval from the draw signal to each player's first in-bounds shot, including a miss. A player who never shoots adds no sample. The leaderboard ranks by wins, then kills, then player name.
- Invalid draw cues, reactions under 100 ms, and excessive message bursts during a duel are stored as review flags. Network latency contributes to the measured reaction time. Flags alone do not disqualify a player.

## Architecture

A single asynchronous aiohttp process serves the built frontend, HTTP endpoints and WebSockets. It owns one in-memory matchmaking queue and uses event-loop timers for pairs, queue expiry and round expiry. The asyncpg pool permits up to 12 database connections. PostgreSQL runs in its own process. Run one game replica so both players share the same queue and round arbiter. Restarting it clears active sessions. Player profiles and completed round statistics persist in Postgres.

The town signpost leads to the saloon guest register, the sheriff’s leaderboard, the general store merch placeholder, and the telegraph office link to Drwheats on GitHub.

## Develop without Docker

Use Node 22.12+ or Node 24, Python 3.11+ and a dedicated PostgreSQL database. Set `DATABASE_URL` to its connection URL. From this directory:

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
.venv/bin/python backend/server.py
```

The server initializes the game tables on startup. For React development, run `npm run dev` in `frontend/` while the Python server is running on port 8080. Vite proxies HTTP and WebSocket game traffic to that server.

Run the matchmaking and round regression tests from this directory with `python3 -m unittest discover -s tests -v`.
