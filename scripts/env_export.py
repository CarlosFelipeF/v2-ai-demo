"""Print `export NAME='value'` lines for the processes that cannot import settings.py
(the LiteLLM gateway). Meant to be eval'd by scripts/dev.sh into the *child* process
environment only. Nothing is written to disk, and it refuses to print to a terminal or file.

  eval "$(uv run python -m scripts.env_export)"
"""

from __future__ import annotations

import shlex
import stat
import sys
import os

from src.common import settings
from src.common.gateway_env import gateway_env


def main() -> None:
    mode = os.fstat(sys.stdout.fileno()).st_mode
    if not stat.S_ISFIFO(mode):  # only a pipe (command substitution) is acceptable
        sys.exit('Refusing to print secrets anywhere but a pipe. Use: eval "$(uv run python -m scripts.env_export)"')
    for k, v in gateway_env(settings.load()).items():
        print(f"export {k}={shlex.quote(v)}")


if __name__ == "__main__":
    main()
