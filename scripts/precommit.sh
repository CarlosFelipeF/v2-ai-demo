#!/usr/bin/env bash
# Pre-commit guard. Install: ln -sf ../../scripts/precommit.sh .git/hooks/pre-commit
# Uses the private blocklist when present (git-ignored), otherwise the public rules.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
CFG=.gitleaks.toml; [[ -f .gitleaks.private.toml ]] && CFG=.gitleaks.private.toml
exec gitleaks protect --staged --redact --no-banner --config "$CFG"
