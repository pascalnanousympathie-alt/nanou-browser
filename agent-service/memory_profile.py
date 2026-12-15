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


def discard_disconnected_sessions(browser, sessions, revoke_session):
    """Forget dead handles and pending approvals; never close an attached browser.

    A missing browser reference alone is not evidence of a disconnect. No
    session is restored or recreated here. The caller may admit a new context
    through its ordinary creation and capacity checks.
    """
    if browser is None or browser.is_connected():
        return 0
    stale = tuple(sessions)
    sessions.clear()
    for session_id in stale:
        revoke_session(session_id)
    return len(stale)
