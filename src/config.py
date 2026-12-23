import os
import re

FILE = "config.txt"
# Words that find the comment above a value, the comment and the value in a new file.
OPTIONS = {
    "username": ("username", "Put your Steam username here:", ""),
    "message": ("message", "Put your message to send to new invites here ({name} becomes their name, the invite is "
                "accepted for a moment to deliver it, leave blank to only reject)", "I don't accept friend invites!"),
    "allowed": ("never be rejected", "Put the SteamID64 of people who should never be rejected here (17 digits, "
                "separate with commas)", ""),
    "block_after": ("block someone", "Block someone after this many invites (0 = never)", "3"),
    "online": ("online", "Show you as online while the program is running? (yes/no)", "no"),
    "reject_from": ("whose invites", "Whose invites should be rejected? (everyone, chosen = only the countries and "
                    "accounts below, others = everyone except people from these countries)", "everyone"),
    "countries": ("countries or regions", "Countries or regions for the line above (codes like TR and US or regions "
                  "like Europe, separate with commas)", ""),
    "accounts": ("which accounts", "Which accounts should be rejected from every country? (vac = banned by VAC, "
                 "private = private profile, separate with commas)", ""),
    "min_level": ("steam level", "Reject accounts below this Steam level from every country (0 = any level)", "0"),
    "decline_trades": ("trade offers", "Whose trade offers and trade invites should be declined? (nobody, strangers = "
                       "people who are not your friends, everyone)", "nobody"),
    "notify": ("notification", "Show a notification when someone is rejected? (yes/no)", "yes"),
    "updates": ("new version", "Look for a new version on GitHub once a day? (yes/no)", "yes"),
}
ACCOUNTS = ("vac", "private")

def read():
    if not os.path.exists(FILE):
        return []
    with open(FILE, "rb") as f:
        data = f.read()
    try:
        return data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return data.decode("mbcs", "replace").splitlines()

def find(lines, words):
    """Returns the index of the line below the comment with these words."""
    return next((i for i, line in enumerate(lines, 1) if line.startswith("//") and words in line.lower()), None)

def has_value(lines, index):
    return index is not None and index < len(lines) and not lines[index].startswith("//")

def value(lines, words):
    index = find(lines, words)
    return lines[index].strip() if has_value(lines, index) else ""

def load():
    lines = read()
    values = {name: value(lines, words) if lines else default for name, (words, _, default) in OPTIONS.items()}
    for name in ("allowed", "countries", "accounts"):
        values[name] = [" ".join(entry.split()) for entry in values[name].split(",") if entry.strip()]
    values["accounts"] = [kind for kind in ACCOUNTS if kind in map(str.lower, values["accounts"])]
    for name in ("block_after", "min_level"):
        values[name] = int(values[name]) if values[name].isdecimal() else 0
    values["online"] = values["online"].lower() == "yes"
    for name in ("notify", "updates"):
        values[name] = values[name].lower() != "no"
    # Anything else must not decline a trade by accident.
    if values["decline_trades"].lower() not in ("strangers", "everyone"):
        values["decline_trades"] = "nobody"
    values["decline_trades"] = values["decline_trades"].lower()
    reject_from = values["reject_from"].lower()
    values["reject_from"] = reject_from if reject_from in ("chosen", "others") else "everyone"
    return values

def save(**changes):
    lines = read()
    if not lines:
        changes = {**load(), **changes}
    for name, new in changes.items():
        words, comment, _ = OPTIONS[name]
        if isinstance(new, bool):
            new = "yes" if new else "no"
        elif isinstance(new, list):
            new = ", ".join(new)
        new = " ".join(str(new).splitlines())
        # It would be taken for a comment.
        new = " " + new if new.startswith("//") else new

        index = find(lines, words)
        if index is None:
            lines.append("// " + comment)
            index = len(lines)
        lines[index:index + has_value(lines, index)] = [new]

    with open(FILE + ".new", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(FILE + ".new", FILE)

def steam_id(person):
    found = re.search(r"(?<!\d)76561[12]\d{11}(?!\d)", person)
    return int(found.group()) if found else None
