#!/usr/bin/env bash
# Cria o ambiente Python 3.12.13 e instala as dependências do projeto.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  if command -v conda >/dev/null 2>&1; then
    conda create -p .venv python=3.12.13 -y -q
  elif command -v python3.12 >/dev/null 2>&1; then
    python3.12 -m venv .venv
  else
    echo "Python 3.12.13 não encontrado. Instale o Python 3.12.13 ou configure conda." >&2
    exit 1
  fi
fi

.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt

if command -v hermes >/dev/null 2>&1; then
  hermes skills trust . >/dev/null 2>&1 || true
fi

echo "Ambiente pronto: .venv/bin/python"