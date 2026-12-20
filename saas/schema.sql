CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, rev INTEGER NOT NULL, payload TEXT NOT NULL);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS access (digest TEXT PRIMARY KEY, uid TEXT NOT NULL, expiry BIGINT NOT NULL, kind TEXT NOT NULL);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS access_uid ON access(uid);
CREATE TABLE IF NOT EXISTS movements (
 uid TEXT NOT NULL, operation TEXT NOT NULL, at_ms BIGINT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(uid,operation), FOREIGN KEY(uid) REFERENCES accounts(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS movement_time ON movements(uid,at_ms);
