#!/usr/bin/env bash
set -euo pipefail
cp scripts/pre-commit .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
echo "Installed pre-commit secret scan."
