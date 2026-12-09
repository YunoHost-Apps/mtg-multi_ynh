#!/usr/bin/python3
import json
import os
import re
import tempfile
import time
import urllib.request

INSTALL_DIR = "__INSTALL_DIR__"
STATS_URL = "http://127.0.0.1:__PORT_API__/stats"
SECRETS_FILE = os.path.join(INSTALL_DIR, "conf", "secrets.toml")
ACTIVITY_FILE = os.path.join(INSTALL_DIR, "conf", "activity.json")
USER_RE = re.compile(r'^"([a-z0-9_.-]+)"\s*=\s*"[0-9a-fA-F]+"$', re.IGNORECASE)


def read_users():
    users = set()
    try:
        with open(SECRETS_FILE, encoding="utf-8") as handle:
            for line in handle:
                match = USER_RE.match(line.strip())
                if match:
                    users.add(match.group(1))
    except FileNotFoundError:
        pass
    return users


def timestamp(value):
    if isinstance(value, (int, float)):
        return max(0, int(value))
    if not isinstance(value, str) or not value:
        return 0
    try:
        value = value.replace("Z", "+00:00")
        return max(0, int(__import__("datetime").datetime.fromisoformat(value).timestamp()))
    except (ValueError, OverflowError):
        return 0


def read_activity(now):
    try:
        with open(ACTIVITY_FILE, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (FileNotFoundError, OSError, ValueError, TypeError):
        return {"since": now, "last_seen": {}}, False
    if not isinstance(raw, dict) or not isinstance(raw.get("last_seen"), dict):
        return {"since": now, "last_seen": {}}, True
    since = raw.get("since")
    return {
        "since": int(since) if isinstance(since, int) and since > 0 else now,
        "last_seen": raw["last_seen"],
    }, True


def merged_activity(stats, now):
    current_users = read_users()
    activity, existed = read_activity(now)
    stored = {}
    for user, value in activity["last_seen"].items():
        if user in current_users and isinstance(value, int) and value > 0:
            stored[user] = value

    stats_users = stats.get("users", {})
    if not isinstance(stats_users, dict):
        stats_users = {}
    for user in current_users:
        live = stats_users.get(user)
        if not isinstance(live, dict):
            continue
        seen = timestamp(live.get("last_seen"))
        try:
            connected = int(live.get("connections", 0)) > 0
        except (TypeError, ValueError):
            connected = False
        if connected:
            seen = now
        if seen > 0:
            stored[user] = max(stored.get(user, 0), seen)

    return {"since": activity["since"], "last_seen": dict(sorted(stored.items()))}, existed


def write_atomic(content):
    directory = os.path.dirname(ACTIVITY_FILE)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".activity.json.", dir=directory)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(content, handle, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, ACTIVITY_FILE)
        os.chmod(ACTIVITY_FILE, 0o600)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def main():
    with urllib.request.urlopen(STATS_URL, timeout=2) as response:
        stats = json.load(response)
    if not isinstance(stats, dict):
        raise ValueError("stats payload is not an object")

    now = int(time.time())
    current, existed = merged_activity(stats, now)
    previous, _ = read_activity(now)
    previous["last_seen"] = {
        user: value
        for user, value in previous["last_seen"].items()
        if isinstance(value, int) and value > 0
    }
    if not existed or current != previous:
        write_atomic(current)
    else:
        os.chmod(ACTIVITY_FILE, 0o600)


if __name__ == "__main__":
    main()
