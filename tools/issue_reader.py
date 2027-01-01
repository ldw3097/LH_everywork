"""Create a read-only account using a generated high-entropy access secret."""

import argparse
import hashlib
import os
import re
import secrets
from pathlib import Path


def issue(dest: Path, user: str):
    if not re.fullmatch("[A-Za-z0-9._-]{1,64}", user):
        raise ValueError("Use an ASCII account identifier")
    existing = dest.read_text(encoding="ascii").splitlines() if dest.exists() else []
    if any(row.split("\t")[0] == user for row in existing):
        raise ValueError("Account already exists")
    secret = secrets.token_urlsafe(32)
    hashed = hashlib.sha256(f"{user}:{secret}".encode()).hexdigest()
    with os.fdopen(
        os.open(dest, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600),
        "a",
        encoding="ascii",
    ) as f:
        f.write(f"{user}\t{hashed}\n")
    return secret


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("file", type=Path)
    cli.add_argument("user")
    args = cli.parse_args()
    print(issue(args.file, args.user))
