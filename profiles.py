import re
from types import SimpleNamespace
from xml.etree import ElementTree

import gevent
import gevent.lock
import requests

URL = "https://steamcommunity.com/profiles/{}/"
COUNTRY = re.compile(r'class="profile_flag"[^>]*/countryflags/(\w\w)\.gif')
LEVEL = re.compile(r'class="[^"]*\bpersona_level"[^\n]*?class="friendPlayerLevelNum">(\d+)<')

# Steam refuses many requests at once.
one_at_a_time = gevent.lock.Semaphore()

def get(steam_id, **params):
    """Returns a profile page as text, nothing if Steam cannot be reached."""
    for pause in (5, 30, 0):
        with one_at_a_time:
            try:
                page = requests.get(URL.format(steam_id), params=params, timeout=10)
                if page.ok:
                    return page.text
            except requests.RequestException:
                pass
        gevent.sleep(pause)
    return ""

def read_account(steam_id):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", get(steam_id, xml=1))
    try:
        # People could write the same words into their name, only real elements count.
        return {element.tag: element.text for element in ElementTree.fromstring(text)}
    except ElementTree.ParseError:
        return {}

def load(steam_id, account=False):
    """Reads what everyone can see about someone, the account is only needed to tell suspicious ones apart."""
    page = get(steam_id)
    country, level = COUNTRY.search(page), LEVEL.search(page)
    fields = read_account(steam_id) if account else {}
    return SimpleNamespace(country=country[1].upper() if country else "",
                           # Private profiles do not show it.
                           level=int(level[1]) if level else None,
                           vac=fields.get("vacBanned") == "1",
                           private=fields.get("privacyState", "public") != "public")
