"""Store temporary AWS credentials (from the AWS access portal "Access keys" page) as a named profile.

  uv run python -m scripts.aws_creds --profile ai-trace-demo

* Three HIDDEN prompts: access key ID, secret access key, session token. Nothing is echoed or logged.
* Written to ~/.aws/credentials (mode 600) under [<profile>]; any existing section of that name is replaced.
* Verified immediately with sts:GetCallerIdentity; prints only the account ID and the role/user name.
* Temporary credentials expire (typically 1-12 h). When they do, run this again.
"""

from __future__ import annotations

import argparse
import configparser
import getpass
import os
import re
import stat
import sys
from pathlib import Path

CRED_FILE = Path(os.environ.get("AWS_SHARED_CREDENTIALS_FILE", Path.home() / ".aws" / "credentials"))
KEY_ID = re.compile(r"^(AKIA|ASIA)[A-Z0-9]{16}$")


def ask(label: str) -> str:
    v = getpass.getpass(f"{label}: ").strip()
    if not v or re.search(r"\s", v):
        sys.exit(f"{label}: empty or contains whitespace; nothing was saved.")
    return v


def main(profile: str) -> None:
    key_id = ask("AWS access key ID (starts with ASIA...)")
    if not KEY_ID.match(key_id):
        sys.exit("That does not look like an AWS access key ID (AKIA/ASIA + 16 characters). Nothing was saved.")
    secret = ask("AWS secret access key")
    if len(secret) != 40:
        sys.exit(f"A secret access key is 40 characters; this is {len(secret)}. Nothing was saved.")
    token = ask("AWS session token (long value)")
    if len(token) < 100:
        sys.exit("A session token is a long value (hundreds of characters). Nothing was saved.")

    CRED_FILE.parent.mkdir(mode=0o700, exist_ok=True)
    cfg = configparser.RawConfigParser()
    cfg.read(CRED_FILE)
    cfg[profile] = {"aws_access_key_id": key_id, "aws_secret_access_key": secret, "aws_session_token": token}
    fd = os.open(CRED_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        cfg.write(f)
    os.chmod(CRED_FILE, stat.S_IRUSR | stat.S_IWUSR)
    print(f"Saved profile [{profile}] in {CRED_FILE} (permissions 600).")

    import boto3

    try:
        ident = boto3.Session(profile_name=profile).client("sts").get_caller_identity()
    except Exception as exc:  # noqa: BLE001 - show the type only; messages can contain request details
        sys.exit(f"Saved, but AWS rejected the credentials ({type(exc).__name__}). They may have expired or been copied wrongly.")
    who = ident["Arn"].split("/")[-2] if ident["Arn"].count("/") >= 2 else ident["Arn"].split("/")[-1]
    print(f"OK: account {ident['Account']}, identity '{who}'.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="ai-trace-demo")
    main(ap.parse_args().profile)
