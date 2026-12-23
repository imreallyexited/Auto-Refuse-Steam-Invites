import os
import re
import threading
import time

FILE = "invites.log"
# Older versions did not save the country.
LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \| (\w+) \| https://steamcommunity\.com/profiles/(\d{17})"
                  r"(?: \| ([A-Z]{2}|-))? \| (.*)")

# The windows delete entries in another thread.
lock = threading.Lock()

def add(result, steam_id, country, name):
    try:
        with lock, open(FILE, "a", encoding="utf-8") as f:
            # The name goes last, so nobody can fake the other fields with it.
            print(time.strftime("%Y-%m-%d %H:%M:%S"), result, f"https://steamcommunity.com/profiles/{int(steam_id)}",
                  country or "-", " ".join(name.split()), sep=" | ", file=f)
    except OSError as e:
        print(f"ERROR: Could not save the invite. Reason: {e}")

def parse(line):
    """Returns the time, result, SteamID64, country and name in a line."""
    line = LINE.fullmatch(line)
    return line and (line[1], line[2], int(line[3]), (line[4] or "").strip("-"), line[5])

def read():
    """Returns all entries, the newest one last."""
    try:
        with open(FILE, encoding="utf-8", errors="replace") as f:
            return list(filter(None, map(parse, f.read().splitlines())))
    except OSError:
        return []

def delete(entries):
    entries = set(entries)
    with lock:
        with open(FILE, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        with open(FILE + ".new", "w", encoding="utf-8") as f:
            f.writelines(line + "\n" for line in lines if parse(line) not in entries)
        os.replace(FILE + ".new", FILE)

def times_rejected(steam_id):
    """Counts the invites since the last time this person was blocked or unblocked."""
    count = 0
    for _, result, who, _, _ in read():
        if who == int(steam_id) and result != "declined":
            count = count + 1 if result == "rejected" else 0
    return count

def blocked(entries):
    """Returns the SteamID64 of everyone who is still blocked."""
    last = {who: result for _, result, who, _, _ in entries if result in ("blocked", "unblocked")}
    return {who for who, result in last.items() if result == "blocked"}
