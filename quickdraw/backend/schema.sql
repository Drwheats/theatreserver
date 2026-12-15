CREATE TABLE IF NOT EXISTS players (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    token_hash bytea NOT NULL UNIQUE,
    wins bigint NOT NULL DEFAULT 0,
    kills bigint NOT NULL DEFAULT 0,
    deaths bigint NOT NULL DEFAULT 0,
    assists bigint NOT NULL DEFAULT 0,
    shot_ms_total bigint NOT NULL DEFAULT 0,
    shot_count bigint NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS player_names ON players (lower(name));
CREATE INDEX IF NOT EXISTS ranked_players ON players (wins DESC, kills DESC, name, id)
    WHERE wins > 0 OR deaths > 0;
CREATE TABLE IF NOT EXISTS rounds (
    id uuid PRIMARY KEY,
    player_a uuid NOT NULL REFERENCES players,
    player_b uuid NOT NULL REFERENCES players,
    winner uuid REFERENCES players,
    reason text NOT NULL CHECK (reason IN ('hit', 'forfeit', 'timeout')),
    shot_ms integer,
    finished_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS anti_cheat_flags (
    round_id uuid NOT NULL REFERENCES rounds,
    player_id uuid NOT NULL REFERENCES players,
    reason text NOT NULL,
    PRIMARY KEY (round_id, player_id, reason)
);
