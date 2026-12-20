#!/usr/bin/env bash
# Ephemeral loopback PostgreSQL for Decision Desk integration testing. No credentials printed.
set -euo pipefail
test "$#" -gt 0 || { echo 'Usage: pg-test.sh command [args ...]' >&2; exit 2; }
# Run from an activated environment containing requirements.txt and pgserver==0.1.4.
# This temporary server is for synthetic tests. It is never exposed externally.
if [[ $(id -u) == 0 ]]; then echo "Run as a normal user." >&2; exit 1; fi
pgbin="$(python -c 'import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec("pgserver").origin).parent / "pginstall/bin")')"
export PATH="$pgbin:$PATH"
here=/tmp
saved_umask=$(umask)
umask 077
work=$(mktemp -d "$here/instance.XXXXXXXX")
export PGDATA="$work/db"
cleanup() {
    if [[ -f "$PGDATA/postmaster.pid" ]]; then
        pg_ctl -D "$PGDATA" -m fast -w stop >/dev/null || { echo 'Could not shut down ephemeral instance.' >&2; return; }
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
python -c 'import secrets; print(secrets.token_hex(32))' > "$work/password"
export PGPORT="$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
export PGUSER=desk_test PGHOST=127.0.0.1 PGDATABASE=postgres PGPASSFILE="$work/passfile"
printf '%s:%s:%s:%s:%s\n' "$PGHOST" "$PGPORT" "$PGDATABASE" "$PGUSER" "$(cat "$work/password")" >"$PGPASSFILE"
initdb -D "$PGDATA" -U "$PGUSER" -E UTF8 --locale=C --auth=scram-sha-256 --pwfile="$work/password" --no-sync >"$work/init.log"
rm -f "$work/password"
cat >> "$PGDATA/postgresql.conf" <<EOF
listen_addresses='127.0.0.1'
port=$PGPORT
unix_socket_directories=''
EOF
if ! pg_ctl -D "$PGDATA" -l "$work/postgres.log" -w start >/dev/null; then
    cat "$work/postgres.log" >&2; exit 1
fi
export DECISION_DSN="host=127.0.0.1 port=$PGPORT dbname=$PGDATABASE user=$PGUSER passfile=$PGPASSFILE"
umask "$saved_umask"
psql -X -At -c "SELECT 'Temporary PostgreSQL ' || current_setting('server_version')" >&2
"$@"
