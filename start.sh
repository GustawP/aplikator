#!/bin/sh
cd "$(dirname "$0")" || exit 1
[ -f .env ] || cp .env.example .env
if ! cmp -s requirements.txt .venv/requirements.txt; then
  if command -v uv >/dev/null 2>&1; then
    { [ -d .venv ] || uv venv --python 3.12 .venv; } && uv pip install --python .venv/bin/python -r requirements.txt || exit 1
  else
    { [ -d .venv ] || python3 -m venv .venv; } && .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt || exit 1
  fi
  cp requirements.txt .venv/requirements.txt
fi
exec .venv/bin/python -m app "$@"
