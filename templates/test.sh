#!/bin/bash
set -euo pipefail
cd /app
mkdir -p /logs/verifier
python3 "$(dirname "$0")/grade.py"
