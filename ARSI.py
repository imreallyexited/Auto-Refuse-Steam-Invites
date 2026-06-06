import ctypes
import io
import os
import sys
import time
from functools import partial

import tray

BACKGROUND = "--background" in sys.argv

os.chdir(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))

if tray.already_running():
    if not BACKGROUND:
        tray.open_other_copy()
    sys.exit()

class TimedLog(io.TextIOWrapper):
    line_start = True

    def write(self, text):
        for line in text.splitlines(True):
            if self.line_start and line.strip():
                super().write(time.strftime("[%Y-%m-%d %H:%M:%S] "))
            super().write(line)
            self.line_start = line.endswith("\n")
        return len(text)

if BACKGROUND or sys.stdout is None:
    try:
        if os.path.getsize("ARSI.log") > 1_000_000:
            os.replace("ARSI.log", "ARSI.old.log")
    except OSError:
        pass
    sys.stdout = sys.stderr = TimedLog(open("ARSI.log", "ab"), encoding="utf-8", line_buffering=True)

# Fix for Google Protobuf error
os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"

# Patching gevent and socket for Steam client
import gevent.event
import gevent.monkey
import gevent.pool
gevent.monkey.patch_socket()
gevent.monkey.patch_ssl()

# Patch for eventemitter module
try:
    import gevent_eventemitter
    sys.modules['eventemitter'] = gevent_eventemitter
except ImportError:
    pass

from steam.client import SteamClient
from steam.enums import EChatEntryType, EFriendRelationship, EPersonaState, EResult
from steam.enums.emsg import EMsg

import config
import countries
import history
import profiles
import steam_login
import steam_socket
import trades
import updates
import windows

# Steam is busy, the account itself is fine.
TEMPORARY_ERRORS = (EResult.Fail, EResult.NoConnection, EResult.Busy, EResult.Timeout, EResult.ServiceUnavailable,
                    EResult.TryAnotherCM, EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle)
# The saved login was cancelled or the password was changed.
LOGIN_ERRORS = (EResult.InvalidPassword, EResult.AccessDenied, EResult.Expired, EResult.Revoked)
MB_ICONERROR, MB_SETFOREGROUND = 0x10, 0x10000
TRADE_OFFERS = 1

# --- HELPER FUNCTIONS: END THE PROGRAM ---
def fail(problem):
    print(f"\n{problem}")
    if not BACKGROUND:
        ctypes.windll.user32.MessageBoxW(None, problem, tray.TITLE, MB_ICONERROR | MB_SETFOREGROUND)
    leave()

def leave():
    icon.remove()
    sys.stdout.flush()
    # Python would wait forever for the thread of the windows.
    os._exit(0)

# --- HELPER FUNCTION: LET THE OTHER THREADS USE THE STEAM CLIENT ---
def on_main_thread(function, *args):
    loop.run_callback_threadsafe(gevent.spawn, function, *args)

print("\n" + "="*40)
print(f"   Auto-Refuse-Steam-Invites {updates.VERSION}")
print("   Github: github.com/imreallyexited/Auto-Refuse-Steam-Invites")
print("="*40 + "\n")

loop = gevent.get_hub().loop
last_replaced = 0
temporary_friends = set()
rejections = gevent.pool.Group()
trade_news = gevent.event.Event()
news = []
client = SteamClient()
client.connection = steam_socket.WebSocketConnection()
client.auto_discovery = False
username, token = "", None

def apply_settings():
    global settings, message, block_after, allowed, chosen_countries
    settings = config.load()
    message, block_after = settings["message"], settings["block_after"]
    allowed = set(map(config.steam_id, settings["allowed"])) - {None}
    for person in settings["allowed"]:
        if not config.steam_id(person):
            print(f"WARNING: '{person}' in the allow list is not a SteamID64.")
    chosen_countries, unknown = countries.parse(settings["countries"])
    for entry in unknown:
        print(f"WARNING: '{entry}' is not a country or region.")

    # Offline would also turn off chat, which the message needs.
    client.persona_state = EPersonaState.Online if settings["online"] else EPersonaState.Invisible
    if client.logged_on:
        client.change_status(persona_state=client.persona_state)
    trade_news.set()

def show_status(text, connected=False):
    icon.status(text)
    windows.run(windows.show_status, text, connected, username if token else "")

def get_token(refused=False):
    global username
    token = None if refused else steam_login.load(username)
    if not token:
        print("Waiting for your Steam login in the window...")
        show_status("Waiting for your login")
        problem = "The saved login is not valid anymore." if os.path.exists(steam_login.FILE) else ""
        steam_login.forget()
        username, token = steam_login.ask(username, problem) or (username, None)
        if not token:
            print("\nThe login window was closed.")
            leave()
        config.save(username=username)
    return token

def log_out():
    global token
    # Nobody may stay in the friend list of the old account.
    for _ in range(200):
        if not (temporary_friends and client.logged_on):
            break
        client.sleep(0.1)
    # The next account may be friends with them.
    rejections.kill()
    temporary_friends.clear()
    trades.log_out()
    steam_login.forget()
    token = None
    client.emit("log_out")
    client.disconnect()

def set_blocked(steam_id, country, name, wanted):
    """Used by the buttons in the window."""
    result = block(steam_id, wanted)
    if result == EResult.OK:
        history.add("blocked" if wanted else "unblocked", steam_id, country, name)
        print(f"\nACTION: {'Blocked' if wanted else 'Unblocked'} {name}")
    else:
        windows.run(windows.show_problem, f"Steam did not {'block' if wanted else 'unblock'} {name} ({result.name}).")

def stop():
    print("\nStopped from the tray icon.")
    # Give people who were accepted for the message time to be removed.
    for _ in range(200):
        if not temporary_friends:
            break
        time.sleep(0.1)
    leave()

def tray_menu():
    files = [(f"Open {name}", partial(os.startfile, os.path.abspath(name)))
             for name in ("ARSI.log", "invites.log") if os.path.exists(name)]
    return [("Open", open_window), ("Settings", partial(windows.run, windows.open_settings)), *files, ("Stop", stop)]

def open_window():
    windows.run(windows.open_main)

windows.start(save=partial(on_main_thread, apply_settings), log_out=partial(on_main_thread, log_out),
              set_blocked=partial(on_main_thread, set_blocked))
icon = tray.Icon(tray_menu, open_window)

try:
    username = config.load()["username"]
    apply_settings()
    if config.value(config.read(), "password"):
        print("NOTE: The program does not use the password and secrets in config.txt anymore, you should delete them.")
except Exception as e:
    fail(f"Could not read config.txt: {e}")

@client.on("error")
def handle_error(result):
    print(f"\nSteam Error: {result}")

@client.on("logged_on")
def handle_logged_on():
    print(f"SUCCESS: Logged in as '{client.user.name}'")
    show_status(f"Connected as {client.user.name}", connected=True)
    print("MODE: Auto-Refuse Invites is ACTIVE.")
    print("-" * 30)
    print("Waiting for invites...")

@client.on("disconnected")
def handle_disconnect():
    print("\nDisconnected from Steam.")

@client.on(EMsg.ClientLoggedOff)
def handle_logged_off(msg):
    global last_replaced
    if msg.body.eresult == EResult.LogonSessionReplaced:
        # Two running copies would keep kicking each other out.
        if time.time() - last_replaced < 3600:
            fail("Another copy of this program is using the same account. Stopping this one.")
        last_replaced = time.time()

def is_waiting(user):
    # The list is empty while disconnected and new after that, only user.relationship could be outdated.
    return user in client.friends and user.relationship == EFriendRelationship.RequestRecipient

def send_message(user, user_id):
    try:
        # The library loads this by name, so PyInstaller only finds it here.
        import steam.protobufs.steammessages_friendmessages_pb2

        # Without a pending invite, add() would send one to them.
        if not is_waiting(user):
            return

        # Steam only delivers messages between friends.
        temporary_friends.add(user.steam_id)
        client.friends.add(user)
        for _ in range(100):
            if user.relationship == EFriendRelationship.Friend:
                break
            client.sleep(0.1)

        # user.send_message() would hide the answer.
        reply = client.send_um_and_wait("FriendMessages.SendMessage#1", {
            "steamid": user.steam_id,
            "chat_entry_type": EChatEntryType.ChatMsg,
            "message": message.replace("{name}", user_id),
        })
        result = EResult(reply.header.eresult) if reply else EResult.Timeout
        if result == EResult.OK:
            print(f"ACTION: Sent your message to {user_id}")
        else:
            print(f"WARNING: Steam did not deliver your message to {user_id} ({result.name})")
    except Exception as e:
        print(f"ERROR: Could not send message. Reason: {e}")

def block(steam_id, wanted=True):
    try:
        # Loaded by name as well.
        import steam.protobufs.steammessages_player_pb2

        return EResult(client.friends.block(steam_id) if wanted else client.friends.unblock(steam_id))
    except Exception as e:
        print(f"ERROR: Could not block or unblock. Reason: {e}")
        return EResult.Fail

def find_reasons(profile):
    """Returns why someone is rejected while not everyone is, the invite is left for the user without a reason."""
    kinds = ("vac", "VAC ban"), ("private", "private profile")
    reasons = [text for kind, text in kinds if kind in settings["accounts"] and getattr(profile, kind)]
    if profile.level is not None and profile.level < settings["min_level"]:
        reasons.append(f"level {profile.level}")

    country = countries.NAMES.get(profile.country, profile.country)
    if settings["reject_from"] == "others":
        unwanted = profile.country not in chosen_countries
    else:
        unwanted = profile.country in chosen_countries or chosen_countries and not country
    return reasons + [country or "no country"] if unwanted else reasons

def remember(result, steam_id, country, name):
    history.add(result, steam_id, country, name)
    if settings["notify"]:
        news.append((result, name))
        if len(news) == 1:
            gevent.spawn(tell)

def tell():
    # Many invites in a row only get one notification.
    seen = 0
    while seen < len(news):
        seen = len(news)
        client.sleep(3)
    names, declined = [name for _, name in news], [result for result, _ in news].count("declined")
    counts = (len(news) - declined, "invite", "rejected"), (declined, "trade", "declined")
    news.clear()
    title = ", ".join(f"{count} {thing}{'s' if count > 1 else ''} {done}" for count, thing, done in counts if count)
    icon.tell(title, ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else ""))

@client.friends.on("friend_invite")
def handle_invite(user):
    rejections.spawn(reject_invite, user)

def reject_invite(user):
    # Try to get username, fallback to Steam ID
    try:
        user_id = user.name if user.name else str(user.steam_id)
    except:
        user_id = "Unknown User"

    if user.steam_id in allowed:
        print(f"\nALLOWED: Invite from {user_id} is left for you.")
        return

    everyone = settings["reject_from"] == "everyone"
    profile = profiles.load(user.steam_id, account=settings["accounts"] and not everyone)
    # Answered or withdrawn in the meantime
    if not is_waiting(user):
        return
    reasons = [] if everyone else find_reasons(profile)
    if not everyone and not reasons:
        country = countries.NAMES.get(profile.country, "no country")
        print(f"\nALLOWED: Invite from {user_id} ({country}) is left for you.")
        return

    print(f"\nDETECTED: Invite from {user_id}" + (f" ({', '.join(reasons)})" if reasons else ""))
    invites = history.times_rejected(user.steam_id) + 1
    unwanted = 0 < block_after <= invites
    if message and not unwanted:
        send_message(user, user_id)
    try:
        client.friends.remove(user)
        print(f"ACTION: Rejected invite from {user_id}")
    except Exception as e:
        print(f"ERROR: Could not reject invite. Reason: {e}")

    result = "rejected"
    if unwanted:
        answer = block(user.steam_id)
        if answer == EResult.OK:
            print(f"ACTION: Blocked {user_id} after {invites} invites.")
            result = "blocked"
        else:
            print(f"WARNING: Steam did not block {user_id} ({answer.name})")
    remember(result, user.steam_id, profile.country, user_id)

def may_decline(steam_id):
    # Friends are unknown until their list arrives.
    if not client.friends.ready or steam_id in allowed:
        return False
    friend = steam_id in client.friends and client.friends[steam_id].relationship == EFriendRelationship.Friend
    return (settings["decline_trades"] == "everyone" or
            settings["decline_trades"] == "strangers" and (not friend or steam_id in temporary_friends))

def watch_trades():
    while True:
        trade_news.wait(trades.PAUSE)
        trade_news.clear()
        if settings["decline_trades"] == "nobody" or not client.friends.ready:
            continue
        try:
            own_steam_id = client.steam_id
            if not trades.log_in(client, token):
                print("WARNING: Steam did not let the program read your trade offers.")
                continue
            for offer, steam_id in trades.read_offers():
                if may_decline(steam_id):
                    declined = trades.decline_offer(offer, own_steam_id)
                    name = client.get_user(steam_id).name or str(steam_id)
                    if declined:
                        print(f"\nACTION: Declined a trade offer from {name}")
                        remember("declined", steam_id, profiles.load(steam_id).country, name)
                    else:
                        print(f"\nWARNING: Steam did not decline the trade offer from {name}")
        except Exception as e:
            # The text of the error can contain the login.
            print(f"WARNING: Could not check your trade offers ({type(e).__name__}).")

def watch_updates():
    while True:
        version = updates.find() if settings["updates"] else ""
        if version:
            print(f"\nVersion {version} is out: {updates.PAGE}")
            windows.run(windows.show_update, version)
            icon.tell(f"Version {version} is out", "Click here to open the download page",
                      partial(os.startfile, updates.PAGE))
        client.sleep(updates.PAUSE)

@client.on(EMsg.ClientUserNotifications)
def handle_notifications(msg):
    if any(item.user_notification_type == TRADE_OFFERS and item.count for item in msg.body.notifications):
        trade_news.set()

@client.on(EMsg.EconTrading_InitiateTradeProposed)
def handle_trade_invite(msg):
    invite = trades.read_invite(msg)
    if may_decline(invite.other_steamid):
        trades.decline_invite(client, invite)
        name = invite.other_name or client.get_user(invite.other_steamid).name or str(invite.other_steamid)
        print(f"\nACTION: Declined a trade invite from {name}")
        remember("declined", invite.other_steamid, profiles.load(invite.other_steamid).country, name)

@client.friends.on("friend_removed")
def forget_temporary_friend(user):
    temporary_friends.discard(user.steam_id)

@client.friends.on("ready")
def remove_temporary_friends():
    # The connection may have dropped before they were removed.
    for steam_id in list(temporary_friends):
        if steam_id not in client.friends:
            temporary_friends.discard(steam_id)
        elif client.friends[steam_id].relationship != EFriendRelationship.RequestRecipient:
            client.friends.remove(steam_id)
    trade_news.set()

gevent.spawn(watch_trades)
gevent.spawn(watch_updates)
try:
    logged_in_before = False
    refusals = 0
    window_opened = BACKGROUND
    while True:
        token = token or get_token()
        if not window_opened:
            open_window()
            window_opened = True

        print("Connecting to Steam servers...")
        show_status("Connecting...")
        reached = steam_socket.connect(client)
        if not reached:
            print("Could not reach Steam. Trying again every 30 seconds...")
            show_status("Could not reach Steam, trying again...")
        while token and not reached:
            client.wait_event("log_out", timeout=30)
            reached = steam_socket.connect(client)

        # Attempt login
        if token:
            result = steam_login.log_on(client, username, token)
        # Logged out in the meantime
        if not token:
            continue

        if result == EResult.OK:
            logged_in_before = True
            refusals = 0
            if client.logged_on:
                client.wait_event("disconnected")
            continue

        if result in LOGIN_ERRORS:
            # Steam sometimes refuses a valid login too.
            refusals += 1
            if refusals == 3:
                print("\nSteam does not accept the saved login anymore. Please log in again.")
                token = get_token(refused=True)
                refusals = 0
                continue
        elif not (logged_in_before or result in TEMPORARY_ERRORS):
            fail(f"Steam refused the login ({result.name}).")

        delay = 1800 if result in (EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle) else 60
        print(f"Login refused ({result.name}). Trying again in {delay} seconds...")
        reason = "Login refused" if result in LOGIN_ERRORS else "Steam is busy"
        show_status(time.strftime(f"{reason}, next try at %H:%M", time.localtime(time.time() + delay)))
        client.wait_event("log_out", timeout=delay)

except KeyboardInterrupt:
    print("\nStopped by user.")
    leave()
except Exception as GenlError:
    fail(f"Unexpected error: {GenlError!r}")
