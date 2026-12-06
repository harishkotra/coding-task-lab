#!/bin/bash
set -euo pipefail
export PYTHONPATH="$PWD/src:${FACTORY_VERIFIER_DIR:?}"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYTHONDONTWRITEBYTECODE=1
"${FACTORY_PYTHON:?}" -m pytest -q -p parser tests
