#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -x "$repo_dir/.venv/bin/openminion-chatgpt" ]]; then
  echo 'Install first: uv venv --python 3.11 .venv && uv pip install -e ".[dev]"' >&2
  exit 1
fi
exec "$repo_dir/.venv/bin/openminion-chatgpt" --state-dir "$repo_dir/.openminion/chatgpt" "${@:-setup}"
