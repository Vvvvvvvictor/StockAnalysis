#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null; then
  "${PYTHON:-python3.11}" -m venv .bootstrap
  .bootstrap/bin/python -m pip install uv
  export PATH="$PWD/.bootstrap/bin:$PATH"
fi
uv sync --locked --python 3.11 "$@"
uv run --no-sync vrt init
