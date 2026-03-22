import ctypes
import io
import os
import sys
import time
from functools import partial

BACKGROUND = "--background" in sys.argv

os.chdir(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)))

class TimedLog(io.TextIOWrapper):
    line_start = True

    def write(self, text):
        for line in text.splitlines(True):
            if self.line_start and line.strip():
                super().write(time.strftime("[%Y-%m-%d %H:%M:%S] "))
            super().write(line)
            self.line_start = line.endswith("\n")
        return len(text)

if BACKGROUND:
    try:
        if os.path.getsize("ARSI.log") > 1_000_000:
            os.replace("ARSI.log", "ARSI.old.log")
    except OSError:
        pass
    sys.stdout = sys.stderr = TimedLog(open("ARSI.log", "ab"), encoding="utf-8", line_buffering=True)
elif sys.stdout is None:
    # The exe is built without a console so background mode never shows a window.
    ctypes.windll.kernel32.AllocConsole()
    sys.stdin = open("CONIN$")
    sys.stdout = sys.stderr = open("CONOUT$", "w", buffering=1)

# Fix for Google Protobuf error
os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"

# Patching gevent and socket for Steam client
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
import steam_login
import steam_socket
import tray
import windows

# Steam is busy, the account itself is fine.
TEMPORARY_ERRORS = (EResult.Fail, EResult.NoConnection, EResult.Busy, EResult.Timeout, EResult.ServiceUnavailable,
                    EResult.TryAnotherCM, EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle)
# The saved login was cancelled or the password was changed.
LOGIN_ERRORS = (EResult.InvalidPassword, EResult.AccessDenied, EResult.Expired, EResult.Revoked)

# --- HELPER FUNCTION: PREVENT WINDOW CLOSING ---
def pause_and_exit():
    try:
        if not BACKGROUND:
            print("\n" + "="*40)
            input("Program terminated. Press ENTER to exit...")
    finally:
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
print("   Auto-Refuse-Steam-Invites (Alpha)")
print("   Github: github.com/imreallyexited/Auto-Refuse-Steam-Invites")
print("="*40 + "\n")

loop = gevent.get_hub().loop
last_replaced = 0
temporary_friends = set()
rejections = gevent.pool.Group()
client = SteamClient()
client.connection = steam_socket.WebSocketConnection()
client.auto_discovery = False
username, token = "", None

def apply_settings():
    global message, block_after, allowed
    settings = config.load()
    message, block_after = settings["message"], settings["block_after"]
    allowed = set(map(config.steam_id, settings["allowed"])) - {None}
    for person in settings["allowed"]:
        if not config.steam_id(person):
            print(f"WARNING: '{person}' in the allow list is not a SteamID64.")

    # Offline would also turn off chat, which the message needs.
    client.persona_state = EPersonaState.Online if settings["online"] else EPersonaState.Invisible
    if client.logged_on:
        client.change_status(persona_state=client.persona_state)

def get_token(refused=False):
    global username
    token = None if refused else steam_login.load(username)
    if not token:
        print("Waiting for your Steam login in the window...")
        icon.status("Waiting for your login")
        problem = "The saved login is not valid anymore." if os.path.exists(steam_login.FILE) else ""
        steam_login.forget()
        username, token = steam_login.ask(username, problem) or (username, None)
        if not token:
            print("\nLOGIN FAILED! The login was not completed.")
            pause_and_exit()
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
    steam_login.forget()
    token = None
    client.emit("log_out")
    client.disconnect()

def open_settings():
    windows.run(windows.open_settings, username if token else "", partial(on_main_thread, apply_settings),
                partial(on_main_thread, log_out))

def stop():
    print("\nStopped from the tray icon.")
    # Give people who were accepted for the message time to be removed.
    for _ in range(200):
        if not temporary_friends:
            break
        time.sleep(0.1)
    leave()

def tray_menu():
    files = [(f"Open {name}", lambda path=os.path.abspath(name): os.startfile(path), False)
             for name in ("ARSI.log", "invites.log") if os.path.exists(name)]
    return [("Settings", open_settings, False), *files, ("Stop", stop, False)]

windows.start()
icon = tray.Icon(tray_menu)

try:
    username = config.load()["username"]
    apply_settings()
    if config.value(config.read(), "password"):
        print("NOTE: The program does not use the password and secrets in config.txt anymore, you should delete them.")
except Exception as e:
    print(f"ERROR: An issue occurred while reading config:\n{e}")
    pause_and_exit()

@client.on("error")
def handle_error(result):
    print(f"\nSteam Error: {result}")

@client.on("logged_on")
def handle_logged_on():
    print(f"SUCCESS: Logged in as '{client.user.name}'")
    icon.status(f"Connected as {client.user.name}")
    print("MODE: Auto-Refuse Invites is ACTIVE.")
    print("-" * 30)
    print("Waiting for invites... (Close window to stop)")

@client.on("disconnected")
def handle_disconnect():
    print("\nDisconnected from Steam.")
    icon.status("Reconnecting...")

@client.on(EMsg.ClientLoggedOff)
def handle_logged_off(msg):
    global last_replaced
    if msg.body.eresult == EResult.LogonSessionReplaced:
        # Two running copies would keep kicking each other out.
        if time.time() - last_replaced < 3600:
            print("\nAnother copy of this program is using the same account. Stopping this one.")
            pause_and_exit()
        last_replaced = time.time()

def send_message(user, user_id):
    try:
        # The library loads this by name, so PyInstaller only finds it here.
        import steam.protobufs.steammessages_friendmessages_pb2

        # Without a pending invite, add() would send one to them.
        if user.relationship != EFriendRelationship.RequestRecipient:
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

def block(user, user_id, invites):
    try:
        # Loaded by name as well.
        import steam.protobufs.steammessages_player_pb2

        result = EResult(client.friends.block(user))
        if result == EResult.OK:
            print(f"ACTION: Blocked {user_id} after {invites} invites.")
            return True
        print(f"WARNING: Steam did not block {user_id} ({result.name})")
    except Exception as e:
        print(f"ERROR: Could not block. Reason: {e}")
    return False

def save_invite(user, user_id, result):
    try:
        with open("invites.log", "a", encoding="utf-8") as history:
            # The name goes last, so nobody can fake the other fields with it.
            print(time.strftime("%Y-%m-%d %H:%M:%S"), result, f"https://steamcommunity.com/profiles/{int(user.steam_id)}",
                  " ".join(user_id.split()), sep=" | ", file=history)
    except OSError as e:
        print(f"ERROR: Could not save the invite. Reason: {e}")

def times_rejected(user):
    count = 0
    try:
        with open("invites.log", encoding="utf-8", errors="replace") as history:
            for line in history:
                fields = line.split(" | ", 3)
                if len(fields) == 4 and fields[2].endswith(f"/{int(user.steam_id)}"):
                    count = count + 1 if fields[1] == "rejected" else 0
    except OSError:
        pass
    return count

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

    print(f"\nDETECTED: Invite from {user_id}")
    invites = times_rejected(user) + 1
    unwanted = 0 < block_after <= invites
    if message and not unwanted:
        send_message(user, user_id)
    try:
        client.friends.remove(user)
        print(f"ACTION: Rejected invite from {user_id}")
    except Exception as e:
        print(f"ERROR: Could not reject invite. Reason: {e}")

    blocked = unwanted and block(user, user_id, invites)
    save_invite(user, user_id, "blocked" if blocked else "rejected")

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

try:
    logged_in_before = False
    refusals = 0
    while True:
        token = token or get_token()
        print("Connecting to Steam servers...")
        reached = steam_socket.connect(client)
        if not reached:
            print("Could not reach Steam. Trying again every 30 seconds...")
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
            print(f"\nLOGIN FAILED! Error Code: {repr(result)}")
            pause_and_exit()

        delay = 1800 if result in (EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle) else 60
        print(f"Login refused ({result.name}). Trying again in {delay} seconds...")
        client.wait_event("log_out", timeout=delay)

except KeyboardInterrupt:
    print("\nStopped by user.")
    pause_and_exit()
except Exception as GenlError:
    print(f"\nUNEXPECTED ERROR:\n{GenlError!r}")
    pause_and_exit()
