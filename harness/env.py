"""Read .env (KEY=value lines) into os.environ without overwriting what is already set.

Tiny on purpose: no multi-line values. Surrounding quotes ("…" or '…') are removed. Inline comments after "  #" are dropped.
Values that are already in the environment win, so the sandbox's own SIMHOURS_* settings are never replaced.
"""
import os
from pathlib import Path


def load(path=".env"):
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].split("\t#", 1)[0].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]  # KEY="value" is common in .env files: the quotes are not part of the value
        if value:
            os.environ.setdefault(key.strip(), value)
