import base64
import ctypes
import json
import msvcrt
import os
import time
from ctypes import wintypes
from types import SimpleNamespace

import gevent
import requests
from steam import webapi
from steam.core import crypto
from steam.core.msg import MsgProto
from steam.enums import EOSType, EResult
from steam.enums.emsg import EMsg
from steam.steamid import SteamID
from steam.utils import ip4_to_int

FILE = "login.dat"
DEVICE = "Auto-Refuse-Steam-Invites"
STEAM_CLIENT = 1
EMAIL_CODE, APP_CODE, APP_APPROVAL = 2, 3, 4

class BLOB(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

# Windows only lets the same user account decrypt the result.
def crypt(function, data):
    buffer = ctypes.create_string_buffer(data, len(data))
    source, result = BLOB(len(data), ctypes.addressof(buffer)), BLOB()
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))

def save(username, token):
    data = json.dumps({"username": username, "token": token}).encode()
    with open(FILE, "wb") as f:
        f.write(crypt(ctypes.windll.crypt32.CryptProtectData, data))

def load(username):
    try:
        with open(FILE, "rb") as f:
            saved = json.loads(crypt(ctypes.windll.crypt32.CryptUnprotectData, f.read()))
        claims = saved["token"].split(".")[1]
        expires = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["exp"]
        if saved["username"] == username and expires > time.time():
            return saved["token"]
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return None

def forget():
    if os.path.exists(FILE):
        os.remove(FILE)

def type_line(typed, mask=""):
    """Handles one key press, returns the line once Enter is pressed."""
    key = msvcrt.getwch()
    if key == "\x03":
        raise KeyboardInterrupt
    if key in "\x00\xe0":
        msvcrt.getwch()
    elif key == "\b":
        if typed:
            typed.pop()
            for char in "\b \b":
                msvcrt.putwch(char)
    elif key == "\r":
        print()
        line = "".join(typed)
        typed.clear()
        return line
    else:
        typed.append(key)
        msvcrt.putwch(mask or key)
    return None

def ask_password(username):
    print(f"Steam password for {username} (it is not saved): ", end="", flush=True)
    typed, line = [], None
    while line is None:
        line = type_line(typed, "*")
    return line

def call(method, http=webapi.post, **params):
    caller = SimpleNamespace()
    try:
        reply = http("IAuthenticationService", method, 1, caller=caller, params=params)
    except requests.RequestException:
        return EResult.NoConnection, {}
    try:
        result = EResult(int(caller.last_response.headers.get("X-eresult", 1)))
    except ValueError:
        result = EResult.Fail
    return result, reply.get("response", {})

def begin(username, password):
    result, key = call("GetPasswordRSAPublicKey", webapi.get, account_name=username)
    if "publickey_mod" not in key:
        return result, {}
    public_key = crypto.rsa_publickey(int(key["publickey_mod"], 16), int(key["publickey_exp"], 16))
    encrypted = base64.b64encode(crypto.pkcs1v15_encrypt(public_key, password.encode())).decode()
    return call("BeginAuthSessionViaCredentials", account_name=username, encrypted_password=encrypted,
                encryption_timestamp=key["timestamp"], persistence=1, platform_type=STEAM_CLIENT,
                website_id="Community", device_friendly_name=DEVICE)

def confirm(session):
    kinds = [kind["confirmation_type"] for kind in session.get("allowed_confirmations", [])]
    code_kind = next((kind for kind in (APP_CODE, EMAIL_CODE) if kind in kinds), None)
    if APP_APPROVAL in kinds:
        print("Approve the login in the Steam app on your phone" + (" or type its code here:" if code_kind else "."))
    elif code_kind:
        print("Type the code from " + ("the Steam app on your phone:" if code_kind == APP_CODE else "the e-mail Steam sent you:"))

    client_id, typed, next_check = session["client_id"], [], 0
    while True:
        while code_kind and msvcrt.kbhit():
            code = type_line(typed)
            if code:
                result, _ = call("UpdateAuthSessionWithSteamGuardCode", client_id=client_id, steamid=session["steamid"],
                                 code=code.strip().upper(), code_type=code_kind)
                if result not in (EResult.OK, EResult.DuplicateRequest):
                    print(f"Steam refused the code ({result.name}). Try again:")
                next_check = 0
        if time.time() >= next_check:
            result, status = call("PollAuthSessionStatus", client_id=client_id, request_id=session["request_id"])
            if status.get("refresh_token"):
                return status["refresh_token"]
            if result not in (EResult.OK, EResult.NoConnection):
                print(f"The login was not completed ({result.name}).")
                return None
            client_id = status.get("new_client_id", client_id)
            next_check = time.time() + float(session.get("interval", 5))
        gevent.sleep(0.05)

def ask(username):
    while True:
        password = ask_password(username)
        if not password:
            return None
        result, session = begin(username, password)
        if "client_id" in session:
            token = confirm(session)
            if token:
                save(username, token)
                return token
        elif result == EResult.RateLimitExceeded:
            print("Too many logins. Wait half an hour before you try again.")
            return None
        else:
            print(f"Steam refused the login ({result.name}). Press ENTER without a password to cancel.")

def log_on(client, username, token):
    message = MsgProto(EMsg.ClientLogon)
    message.header.steamid = SteamID(type="Individual", universe="Public")
    message.body.protocol_version = 65580
    message.body.client_package_version = 1561159470
    message.body.client_os_type = EOSType.Windows10
    message.body.client_language = "english"
    message.body.should_remember_password = True
    message.body.supports_rate_limit_response = True
    message.body.chat_mode = client.chat_mode
    message.body.obfuscated_private_ip.v4 = ip4_to_int(client.connection.local_address) ^ 0xF00DBAAD
    message.body.account_name = username
    message.body.access_token = token
    client.send(message)

    reply = client.wait_msg(EMsg.ClientLogOnResponse, timeout=30)
    # Lets the library handle the answer first.
    client.sleep(0.5)
    try:
        return EResult(reply.body.eresult) if reply else EResult.Fail
    except ValueError:
        return EResult.Fail
