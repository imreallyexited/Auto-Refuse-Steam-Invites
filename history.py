import re
import time

FILE = "invites.log"
# Older versions did not save the country.
LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \| (\w+) \| https://steamcommunity\.com/profiles/(\d{17})"
                  r"(?: \| ([A-Z]{2}|-))? \| (.*)")

def add(result, steam_id, country, name):
    try:
        with open(FILE, "a", encoding="utf-8") as f:
            # The name goes last, so nobody can fake the other fields with it.
            print(time.strftime("%Y-%m-%d %H:%M:%S"), result, f"https://steamcommunity.com/profiles/{int(steam_id)}",
                  country or "-", " ".join(name.split()), sep=" | ", file=f)
    except OSError as e:
        print(f"ERROR: Could not save the invite. Reason: {e}")

def read():
    """Returns the time, result, SteamID64, country and name of all invites, the newest one last."""
    try:
        with open(FILE, encoding="utf-8", errors="replace") as f:
            found = map(LINE.fullmatch, f.read().splitlines())
    except OSError:
        return []
    return [(line[1], line[2], int(line[3]), (line[4] or "").strip("-"), line[5]) for line in found if line]

def times_rejected(steam_id):
    """Counts the invites since the last time this person was blocked or unblocked."""
    count = 0
    for _, result, who, _, _ in read():
        if who == int(steam_id):
            count = count + 1 if result == "rejected" else 0
    return count

def blocked(entries):
    """Returns the SteamID64 of everyone who is still blocked."""
    last = {who: result for _, result, who, _, _ in entries if result != "rejected"}
    return {who for who, result in last.items() if result == "blocked"}
