#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
docker compose --profile test build tests
exec docker compose --profile test run --rm tests "$@"
