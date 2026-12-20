#!/usr/bin/env bash
# Local throwaway PostgreSQL only. Never read DATABASE_URL or connect to a remote database.
set -eu
umask 077
unset DATABASE_URL PGSERVICE PGHOST PGHOSTADDR
work=$(mktemp -d)
export PGPASSWORD=$(openssl rand -hex 24)
port=$(node --input-type=module -e "import net from 'node:net';const s=net.createServer().listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})")
initdb -D "$work/cluster" --no-locale -E UTF8 -U qa --auth=scram-sha-256 --pwfile=<(echo "$PGPASSWORD") >"$work/log"
start(){ pg_ctl -D "$work/cluster" -o "-k '' -h 127.0.0.1 -p $port" -l "$work/server.log" -w start; }
stop(){ pg_ctl -D "$work/cluster" -w stop; }
start
trap stop EXIT
export NANOU_TEST_PG="postgres://qa:$PGPASSWORD@127.0.0.1:$port/postgres"
node tests/pg.mjs init
stop
start
node tests/pg.mjs verify
