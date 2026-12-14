#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export XTRAINER_PROJECT_ROOT="${XTRAINER_PROJECT_ROOT:-$(cd -- .. && pwd -P)}"
if command -v node >/dev/null 2>&1; then
  task_node="$(command -v node)"
elif [[ -x /usr/lib/chatgpt/resources/cua_node/bin/node ]]; then
  task_node=/usr/lib/chatgpt/resources/cua_node/bin/node
else
  echo '未找到 Node.js，请安装 Node.js 22 或更高版本。' >&2
  exit 1
fi
task_port="${XTRAINER_UI_PORT:-4173}"
if "$task_node" scripts/check-preview.mjs "$task_port"; then exit 0; else
  task_status=$?
  if [[ "$task_status" -ne 10 ]]; then exit "$task_status"; fi
fi
if [[ ! -f node_modules/vite/bin/vite.js ]]; then
  echo '缺少前端依赖，请在 operator_ui 目录执行 npm ci。' >&2
  exit 1
fi
if [[ ! -f dist/client/index.html ]] || [[ -n "$(find src public -type f -newer dist/client/index.html -print -quit)" ]]; then
  "$task_node" node_modules/vite/bin/vite.js build
fi
task_python="${XTRAINER_BACKEND_PYTHON:-}"
if [[ -z "$task_python" ]]; then
  if [[ -n "${CONDA_PREFIX:-}" && -x "$CONDA_PREFIX/bin/python" ]]; then
    task_python="$CONDA_PREFIX/bin/python"
  else
    task_python="$(command -v python3 || command -v python || true)"
  fi
fi
if [[ -z "$task_python" ]] || ! "$task_python" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  echo '工作台需要 Python 3.10 或更高版本。请激活可用的 Conda 环境，或设置 XTRAINER_BACKEND_PYTHON。' >&2
  exit 1
fi
exec "$task_python" -u backend/server.py --port "$task_port"
