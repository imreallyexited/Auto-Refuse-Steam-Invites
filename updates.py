import re

import requests

VERSION = "1.1"
PAGE = "https://github.com/imreallyexited/Auto-Refuse-Steam-Invites/releases/latest"
API = "https://api.github.com/repos/imreallyexited/Auto-Refuse-Steam-Invites/releases/latest"
PAUSE = 24 * 60 * 60

def number(version):
    """Makes versions comparable, 1.10 is newer than 1.9."""
    return [int(part) for part in re.findall(r"\d+", version)]

def find():
    """Returns the newest version on GitHub, nothing if this one is not older."""
    try:
        reply = requests.get(API, timeout=10)
        version = reply.json()["tag_name"].lstrip("v") if reply.ok else ""
    except (requests.RequestException, ValueError, KeyError):
        return ""
    return version if number(version) > number(VERSION) else ""
