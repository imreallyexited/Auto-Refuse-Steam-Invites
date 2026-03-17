import ctypes
import io
import os
import re
import subprocess
import sys
import time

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

import steam_login
import steam_socket
import tray

# Steam is busy, the account itself is fine.
TEMPORARY_ERRORS = (EResult.Fail, EResult.NoConnection, EResult.Busy, EResult.Timeout, EResult.ServiceUnavailable,
                    EResult.TryAnotherCM, EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle)
# The saved login was cancelled or the password was changed.
LOGIN_ERRORS = (EResult.InvalidPassword, EResult.AccessDenied, EResult.Expired, EResult.Revoked)

# --- HELPER FUNCTION: PREVENT WINDOW CLOSING ---
def pause_and_exit():
    if not BACKGROUND:
        print("\n" + "="*40)
        input("Program terminated. Press ENTER to exit...")
    sys.exit()

# --- HELPER FUNCTION: READ THE VALUE BELOW A COMMENT IN CONFIG ---
def setting(name):
    for comment, value in zip(config, config[1:]):
        if comment.startswith("//") and name in comment.lower():
            return "" if value.startswith("//") else value.strip()
    return ""

print("\n" + "="*40)
print("   Auto-Refuse-Steam-Invites (Alpha)")
print("   Github: github.com/imreallyexited/Auto-Refuse-Steam-Invites")
print("="*40 + "\n")

try:
    if not os.path.exists("config.txt"):
        print("ERROR: 'config.txt' not found!")
        print("Please ensure config.txt is in the same folder as the executable.")
        pause_and_exit()

    # Read config lines
    config = open("config.txt", "r+", encoding="utf-8-sig", errors="replace").read().splitlines()
    
    username = setting("username")
    if not username:
        print("ERROR: config.txt file is incomplete or corrupted.")
        print("Please check the username field.")
        pause_and_exit()

    if setting("password"):
        print("NOTE: The program does not use the password and secrets in config.txt anymore, you should delete them.")

except Exception as e:
    print(f"ERROR: An issue occurred while reading config:\n{e}")
    pause_and_exit()

def get_token():
    token = steam_login.load(username)
    if not token and BACKGROUND:
        print("Steam login needed, opening a window for it.")
        program = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
        subprocess.call([*program, "--login"])
        token = steam_login.load(username)
    elif not token:
        token = steam_login.ask(username)

    if not token:
        print("\nLOGIN FAILED! The login was not completed.")
        pause_and_exit()
    return token

if "--login" in sys.argv:
    try:
        get_token()
    except KeyboardInterrupt:
        pass
    sys.exit()

message = setting("message")
block_after = int(setting("block someone")) if setting("block someone").isdecimal() else 0

allowed = set()
for person in filter(None, map(str.strip, setting("never be rejected").split(","))):
    steam_id = re.search(r"7656119\d{10}", person)
    if steam_id:
        allowed.add(int(steam_id.group()))
    else:
        print(f"WARNING: '{person}' in the allow list is not a SteamID64.")

last_replaced = 0
temporary_friends = set()
client = SteamClient()
client.connection = steam_socket.WebSocketConnection()
client.auto_discovery = False
# Offline would also turn off chat, which the message needs.
client.persona_state = EPersonaState.Online if setting("online").lower() == "yes" else EPersonaState.Invisible

def stop():
    print("\nStopped from the tray icon.")
    # Give people who were accepted for the message time to be removed.
    for _ in range(200):
        if not temporary_friends:
            break
        time.sleep(0.1)
    icon.remove()
    os._exit(0)

def tray_menu():
    files = [(f"Open {name}", lambda path=os.path.abspath(name): os.startfile(path), False)
             for name in ("ARSI.log", "invites.log") if os.path.exists(name)]
    return files + [("Start with Windows", tray.toggle_autostart, tray.starts_with_windows()), ("Stop", stop, False)]

icon = tray.Icon(tray_menu)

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
    token = get_token()
    logged_in_before = False
    refusals = 0
    while True:
        print("Connecting to Steam servers...")
        reached = steam_socket.connect(client)
        if not reached:
            print("Could not reach Steam. Trying again every 30 seconds...")
        while not reached:
            client.sleep(30)
            reached = steam_socket.connect(client)

        # Attempt login
        result = steam_login.log_on(client, username, token)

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
                steam_login.forget()
                token = get_token()
                refusals = 0
                continue
        elif not (logged_in_before or result in TEMPORARY_ERRORS):
            print(f"\nLOGIN FAILED! Error Code: {repr(result)}")
            pause_and_exit()

        delay = 1800 if result in (EResult.RateLimitExceeded, EResult.AccountLoginDeniedThrottle) else 60
        print(f"Login refused ({result.name}). Trying again in {delay} seconds...")
        client.sleep(delay)

except KeyboardInterrupt:
    print("\nStopped by user.")
    pause_and_exit()
except Exception as GenlError:
    print(f"\nUNEXPECTED ERROR:\n{GenlError}")
    pause_and_exit()
