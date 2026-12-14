"""Conservative Chromium resource admission for small private hosts."""
from pathlib import Path
import os

MIB = 1024 * 1024
CGROUP_LIMITS = ("/sys/fs/cgroup/memory.max",
                 "/sys/fs/cgroup/memory/memory.limit_in_bytes")


def detected_limit():
    limits = []
    for filename in CGROUP_LIMITS:
        try:
            value = Path(filename).read_text().strip()
            if value.isascii() and value.isdecimal() and 0 < int(value) < (1 << 60):
                limits.append(int(value))
        except (OSError, ValueError):
            pass
    return min(limits) if limits else None


def low_memory_mode(environ=None, limit_bytes=None):
    env = os.environ if environ is None else environ
    limit = detected_limit() if limit_bytes is None else limit_bytes
    if limit is not None and limit <= 768 * MIB:
        return True
    requested = env.get("NANOU_BROWSER_MEMORY_PROFILE", "auto").lower()
    if requested == "standard":
        return False
    if requested != "auto":
        # Unknown explicit profiles fail conservatively.
        return True
    return env.get("RENDER", "").lower() == "true"


def default_viewport(low):
    return {"width": 1024, "height": 768} if low else {"width": 1365, "height": 900}
