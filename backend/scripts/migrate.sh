#!/usr/bin/env sh
# Alembic helper. Run from backend/ (or: docker compose exec backend sh scripts/migrate.sh <cmd>)
set -eu
cd "$(dirname "$0")/.."

cmd="${1:-help}"
shift || true

case "$cmd" in
  up)        alembic upgrade "${1:-head}" ;;                 # apply migrations
  down)      alembic downgrade "${1:--1}" ;;                 # roll back one (or to target)
  new)       [ -n "${1:-}" ] || { echo "usage: migrate.sh new \"message\""; exit 1; }
             alembic revision --autogenerate -m "$1"
             echo ">> Review the generated file in alembic/versions/ before committing." ;;
  check)     alembic check ;;                                # fail if models and DB schema differ
  sql)       alembic upgrade "${1:-head}" --sql ;;           # print DDL for DBA review, no DB changes
  current)   alembic current -v ;;
  history)   alembic history --verbose ;;
  reset)     [ "${ENVIRONMENT:-development}" = "production" ] && { echo "refusing in production"; exit 1; }
             alembic downgrade base && alembic upgrade head ;;
  *) cat <<USAGE
usage: scripts/migrate.sh <command>
  up [rev]        upgrade (default head)
  down [rev]      downgrade (default -1)
  new "message"   autogenerate a revision from model changes
  check           verify models match the database (use in CI)
  sql [rev]       emit SQL without executing (offline mode)
  current         show current revision
  history         list revisions
  reset           downgrade to base and re-upgrade (dev only)
USAGE
  ;;
esac
