import base64
import ctypes
import json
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

import windows

FILE = "login.dat"
DEVICE = "Auto-Refuse-Steam-Invites"
STEAM_CLIENT = 1
EMAIL_CODE, APP_CODE, APP_APPROVAL = 2, 3, 4
PROBLEMS = {
    EResult.InvalidPassword: "Wrong account name or password.",
    EResult.NoConnection: "Could not reach Steam. Check your internet connection.",
    EResult.RateLimitExceeded: "Too many logins. Wait half an hour before you try again.",
    EResult.AccountLoginDeniedThrottle: "Too many logins. Wait half an hour before you try again.",
    EResult.TwoFactorCodeMismatch: "Wrong code. Try again.",
    EResult.InvalidLoginAuthCode: "Wrong code. Try again.",
}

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

def expires(token):
    claims = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["exp"]

def load(username):
    try:
        with open(FILE, "rb") as f:
            saved = json.loads(crypt(ctypes.windll.crypt32.CryptUnprotectData, f.read()))
        if saved["username"] == username and expires(saved["token"]) > time.time():
            return saved["token"]
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return None

def forget():
    if os.path.exists(FILE):
        os.remove(FILE)

def explain(result):
    return PROBLEMS.get(result, f"Steam refused the login ({result.name}).")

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

def confirm(form, session):
    """Waits until the login is approved on the phone or the right code is typed."""
    kinds = [kind["confirmation_type"] for kind in session.get("allowed_confirmations", [])]
    code_kind = next((kind for kind in (APP_CODE, EMAIL_CODE) if kind in kinds), None)
    if APP_APPROVAL in kinds:
        form.ask_code("Approve the login in the Steam app on your phone" +
                      (", or type the code it shows." if code_kind else "."), can_answer=bool(code_kind))
    elif code_kind == APP_CODE:
        form.ask_code("Type the code from the Steam app on your phone.")
    elif code_kind:
        form.ask_code("Type the code that Steam sent to your e-mail.")

    client_id, next_check = session["client_id"], 0
    while not form.closed:
        if not form.codes.empty():
            code, = form.codes.get()
            result, _ = call("UpdateAuthSessionWithSteamGuardCode", client_id=client_id, steamid=session["steamid"],
                             code=code.strip().upper(), code_type=code_kind)
            if result not in (EResult.OK, EResult.DuplicateRequest):
                form.refuse_code(explain(result))
            next_check = 0
        if time.time() >= next_check:
            result, status = call("PollAuthSessionStatus", client_id=client_id, request_id=session["request_id"])
            if status.get("refresh_token"):
                return status["refresh_token"]
            if result not in (EResult.OK, EResult.NoConnection):
                break
            client_id = status.get("new_client_id", client_id)
            next_check = time.time() + float(session.get("interval", 5))
        gevent.sleep(0.1)
    return None

def ask(username, problem):
    """Asks in a window until Steam accepts the login, returns nothing if the window gets closed."""
    form = windows.Login(username)
    while account := form.ask_account(problem):
        username, password = account[0].strip(), account[1]
        result, session = begin(username, password)
        if "client_id" not in session:
            problem = explain(result)
            continue
        token = confirm(form, session)
        if token:
            save(username, token)
            windows.run(form.close)
            return username, token
        problem = "The login was denied or took too long. Try again."
    return None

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
