"""Runs ARSI.py with the real libraries against a fake Steam on 127.0.0.1.

fake_steam.py <ARSI.py> [options]
TEST_SCENARIO holds the scenario as JSON, TEST_REPORT is the file for the result.
Sleeping is 100 times and waiting for answers 10 times faster than normal.
"""
import atexit
import ctypes
import json
import os
import re
import runpy
import signal
import struct
import sys
import threading
import time
import tkinter
from base64 import b64decode, b64encode, urlsafe_b64encode
from ctypes import wintypes
from hashlib import sha1
from types import SimpleNamespace

os.environ["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"] = "python"
import gevent
import gevent.monkey
gevent.monkey.patch_socket()
gevent.monkey.patch_ssl()
import requests
from Cryptodome.Cipher import PKCS1_v1_5
from Cryptodome.PublicKey import RSA
from eventemitter import EventEmitter
from gevent.server import StreamServer
from steam import webapi
from steam.core.msg import MsgProto, get_cmsg, get_um
from steam.enums import EResult
from steam.enums.emsg import EMsg
from steam.utils.proto import clear_proto_bit

APP = sys.argv[1]
FOLDER = os.path.dirname(APP)
OWN_ID = 76561198000000001
PENDING, FRIEND, INVITED_BY_US = 2, 3, 4
KEY = RSA.generate(1024)

scenario = json.loads(os.environ["TEST_SCENARIO"])
steps = scenario.get("steps", [{}])
patience = float(os.environ.get("TEST_PATIENCE", 1))
# "even" makes sleeping exactly as fast as waiting for answers.
speed = 10 / patience if scenario.get("even") else scenario.get("speed", 100)
start, tick = time.time(), time.monotonic()

report = {key: [] for key in ("logons", "events", "delivered", "outgoing", "sent", "sleeps", "errors", "auth",
                              "icon", "menus", "opened", "form", "settings", "windows", "main", "problems",
                              "pages", "xml", "declined", "told", "questions", "github")}
report.update(connections=0, lookups=0, pongs=0, offers_read=0, access_tokens=0)

names = {OWN_ID: "Test Account"}
relations = {}
strangers = set()
tokens = set()
web_token = ""
connections = []
session = {}
registry = {}
window = {}
clicks = []
cut_on = scenario.get("cut_on")
offline_until = start + scenario.get("offline_at_start", 0)

main_greenlet = gevent.getcurrent()
finished = threading.Lock()
real_exit, real_sleep, real_wait = os._exit, gevent.sleep, EventEmitter.wait_event


def now():
    return start + (time.monotonic() - tick) * speed


def finish(reason):
    if not finished.acquire(blocking=False):
        return
    report.update(end=reason, friends=sorted(relations), console=ctypes.windll.kernel32.GetConsoleWindow())
    with open(os.environ["TEST_REPORT"], "w", encoding="utf-8") as f:
        json.dump(report, f)
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.flush()
    real_exit(0)


# Python hangs in a normal exit while the windows have their own thread.
atexit.register(finish, "normal exit")


def give_up():
    time.sleep(scenario.get("deadline", 10) * patience)
    finish("deadline")


def finish_when_done():
    until = scenario.get("until")
    while until:
        real_sleep(0.01)
        logins = sum(result == "OK" for result, _ in report["logons"])
        gone = strangers and not strangers & relations.keys()
        if (logins >= until.get("ok", 0) and len(report["events"]) >= until.get("events", 0)
                and (gone or not until.get("gone"))):
            real_sleep(scenario.get("linger", 0.4) * patience)
            finish("done")


# Time
def fast_sleep(seconds=0, ref=True):
    if gevent.getcurrent() is main_greenlet and seconds >= 1:
        report["sleeps"].append(round(seconds))
    real_sleep(seconds / speed, ref)


def fast_wait(self, event, timeout=None, raises=False):
    if event == "log_out":
        report["sleeps"].append(timeout)
        return real_wait(self, event, timeout / speed, raises)
    return real_wait(self, event, timeout and timeout / 10 * patience, raises)


# Web API
def new_token(days):
    parts = {"alg": "test"}, {"aud": ["client", "web"], "exp": int(now()) + days * 86400}, {"number": len(tokens)}
    token = ".".join(urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in parts)
    tokens.add(token)
    return token


def authentication(method, params):
    report["auth"].append(method)
    if method == scenario.get("fail_once"):
        scenario["fail_once"] = None
        raise requests.ConnectionError("no network")

    if method == "GetPasswordRSAPublicKey":
        return "OK", {"publickey_mod": "%x" % KEY.n, "publickey_exp": "%x" % KEY.e, "timestamp": "123"}

    if method == "BeginAuthSessionViaCredentials":
        password = PKCS1_v1_5.new(KEY).decrypt(b64decode(params.pop("encrypted_password")), b"")
        report["begin"] = params
        if (params["account_name"], password) != ("username", b"password"):
            return scenario.get("begin_result", "InvalidPassword"), {"interval": 5}
        session.clear()
        session.update(id="77", started=now())
        kinds = [{"confirmation_type": kind} for kind in scenario.get("guard", [3, 4])]
        return "OK", {"client_id": "77", "request_id": "cmVx", "interval": 5, "steamid": str(OWN_ID),
                      "allowed_confirmations": kinds}

    if method == "UpdateAuthSessionWithSteamGuardCode":
        assert (params["client_id"], params["steamid"]) == (session["id"], str(OWN_ID)), params
        report["code_type"] = params["code_type"]
        session["approved"] = params["code"] == "ABCDE"
        return scenario.get("code_result", "OK" if session["approved"] else "TwoFactorCodeMismatch"), {}

    assert method == "PollAuthSessionStatus", method
    assert (params["client_id"], params["request_id"]) == (session["id"], "cmVx"), params
    if scenario.get("denied"):
        return "FileNotFound", {}
    approved = now() - session["started"] >= scenario.get("phone", float("inf"))
    if approved or session.get("approved") or scenario.get("guard") == [1]:
        return "OK", {"refresh_token": new_token(200), "access_token": "x", "account_name": "username"}
    if scenario.get("moves") and session["id"] == "77":
        session["id"] = "88"
        return "OK", {"new_client_id": "88"}
    return "OK", {}


def web_api(interface, method, version=1, params=None, caller=None, **kwargs):
    if interface == "IAuthenticationService":
        result, reply = authentication(method, params)
        caller.last_response = SimpleNamespace(headers={"X-eresult": str(int(EResult[result]))})
        return {"response": reply}

    assert (method, params["cmtype"]) == ("GetCMListForConnect", "websockets"), method
    report["lookups"] += 1
    if now() < offline_until:
        raise requests.ConnectionError("no network")
    return {"response": {"serverlist": [{"endpoint": "127.0.0.1:%d" % server.server_port}]}}


def website(url, timeout, params=None):
    if url == updates.API:
        return newest_release()
    return trade_offers(params) if url == trades.OFFERS else profile_page(url, params)


def newest_release():
    version = scenario.get("release")
    report["github"].append(version)
    if version == "offline":
        raise requests.ConnectionError("no network")
    # GitHub answers like this while there is no release.
    reply = {"tag_name": version} if version else {"message": "Not Found"}
    return SimpleNamespace(ok=bool(version), json=lambda: reply)


def trade_offers(params):
    global offline_until
    assert params["access_token"] == web_token, params
    assert (params["get_received_offers"], params["active_only"], params["time_historical_cutoff"]) == (1, 1, 0xFFFFFFFF)
    report["offers_read"] += 1
    problem = scenario["offer_problems"].pop(0) if scenario.get("offer_problems") else None
    if problem == "offline":
        raise requests.ConnectionError("no network for " + params["access_token"])
    if problem == "drop":
        # The answer is still on its way when the connection to Steam is lost.
        offline_until = now() + 0.5 * patience * speed
        connections[-1].close()
        real_sleep(0.2 * patience)
    if problem == "forbidden":
        answer = requests.Response()
        answer.status_code, answer.url = 403, params["access_token"]
        return answer
    offers = [{"tradeofferid": str(number), "accountid_other": who - 76561197960265728, "trade_offer_state": state,
               "is_our_offer": ours} for number, who, state, ours in scenario.get("offers", [])
              if number not in report["declined"] and now() - start >= scenario.get("offers_after", 0)]
    reply = {"trade_offers_received": offers, "next_cursor": 0} if offers else {"next_cursor": 0}
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: {"response": reply})


def answer_trade_offer(url, data, cookies, timeout, allow_redirects):
    """The only thing the program may ever do with a trade offer is to decline it."""
    number = re.fullmatch(r"https://steamcommunity\.com/tradeoffer/(\d+)/decline", url)
    login = "%d%%7C%%7C%s" % (OWN_ID, web_token)
    if not number or allow_redirects or data != {"sessionid": cookies["sessionid"]} or cookies["steamLoginSecure"] != login:
        report["errors"].append("wrong answer to a trade offer: %s" % url)
        return SimpleNamespace(status_code=500)
    if scenario.get("decline_result", 200) == 200:
        report["declined"].append(int(number[1]))
    return SimpleNamespace(status_code=scenario.get("decline_result", 200))


def profile_page(url, params):
    """The parts of a profile on steamcommunity.com that matter, with a name that tries to fake them."""
    steam_id = int(url.removeprefix("https://steamcommunity.com/profiles/").strip("/"))
    report["xml" if params else "pages"].append(steam_id)
    real_sleep(scenario.get("slow_pages", 0) * patience)
    problem = scenario["page_problems"].pop(0) if scenario.get("page_problems") else None
    if problem == "offline":
        raise requests.ConnectionError("no network")
    account = scenario.get("accounts", {}).get(str(steam_id), {})
    if params:
        assert params == {"xml": 1}, params
        fake = "<![CDATA[<privacyState>public</privacyState><vacBanned>0</vacBanned>\x01]]>"
        fields = {"steamID": fake, "privacyState": account.get("privacy", "public"), "vacBanned": account.get("vac", 0),
                  "summary": fake}
        text = "".join("\t<%s>%s</%s>\r\n" % (name, value, name) for name, value in fields.items())
        return SimpleNamespace(ok=not problem, text='<?xml version="1.0" encoding="UTF-8"?><profile>%s</profile>' % text)

    country = scenario.get("countries", {}).get(str(steam_id), "")
    flag = '<img class="profile_flag" src="https://community.fastly.steamstatic.com/public/images/countryflags/%s.gif">'
    fake = "&lt;img class=&quot;profile_flag&quot; src=&quot;/countryflags/us.gif&quot;&gt;"
    level = ('<div class="persona_name persona_level">Level <div class="friendPlayerLevel lvl_0">'
             '<span class="friendPlayerLevelNum">%s</span></div></div>')
    friend = '<div class="friendPlayerLevel lvl_0"><span class="friendPlayerLevelNum">0</span></div>'
    return SimpleNamespace(ok=not problem, text="\n".join((
        "<bdi>%s</bdi>" % fake, flag % country.lower() if country else "",
        level % account["level"] if "level" in account else '<div class="profile_private_info">', friend)))


# Steam server
class Connection:
    def __init__(self, sock):
        self.sock = sock

    def read(self, size):
        data = b""
        while len(data) < size:
            part = self.sock.recv(size - len(data))
            if not part:
                raise OSError("closed")
            data += part
        return data

    def accept(self):
        request = b""
        while not request.endswith(b"\r\n\r\n"):
            request += self.read(1)
        path, *lines = request.decode().split("\r\n")
        headers = dict(line.lower().split(": ", 1)[:1] + line.split(": ", 1)[1:] for line in lines if line)
        assert path == "GET /cmsocket/ HTTP/1.1", path
        key = headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        self.sock.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          b"Sec-WebSocket-Accept: " + b64encode(sha1(key.encode()).digest()) + b"\r\n\r\n")

    def read_frame(self):
        opcode, size = self.read(2)
        assert size & 128, "the client has to mask its messages"
        size &= 127
        if size == 126:
            size, = struct.unpack(">H", self.read(2))
        mask, data = self.read(4), self.read(size)
        return opcode & 15, bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))

    def read_message(self):
        while True:
            opcode, data = self.read_frame()
            if opcode == 10:
                report["pongs"] += 1
            elif opcode == 2:
                return MsgProto(EMsg(clear_proto_bit(struct.unpack_from("<I", data)[0])), data)
            else:
                raise OSError("closed")

    def send_frame(self, opcode, data, more=b""):
        size = bytes([len(data)]) if len(data) < 126 else b"\x7e" + struct.pack(">H", len(data))
        self.sock.sendall(bytes([0x80 | opcode]) + size + data + more)

    def send(self, msg):
        self.send_frame(2, msg.serialize())

    def refuse(self, msg):
        # Steam packs the answer and closes the connection right away.
        data, multi = msg.serialize(), MsgProto(EMsg.Multi)
        multi.body.message_body = struct.pack("<I", len(data)) + data
        self.send_frame(2, multi.serialize(), more=b"\x88\x02\x03\xe8")
        self.close()

    def close(self):
        self.sock.shutdown(2)
        self.sock.close()


def send_relations(connection, incremental, *entries):
    msg = MsgProto(EMsg.ClientFriendsList)
    msg.body.bincremental = incremental
    for steam_id, relation in entries:
        msg.body.friends.add(ulfriendid=steam_id, efriendrelationship=relation)
    connection.send(msg)


def change_relation(connection, steam_id, relation):
    if relation:
        relations[steam_id] = relation
    else:
        relations.pop(steam_id, None)
    send_relations(connection, True, (steam_id, relation))


def cut(connection, moment):
    """Steam handled the request, but the connection drops before the answer arrives."""
    global cut_on, offline_until
    if cut_on != moment:
        return False
    cut_on, offline_until = None, now() + scenario.get("cut_offline", 0) * patience
    connection.close()
    return True


def service_reply(connection, request, result):
    global web_token
    name = request.header.target_job_name
    msg = MsgProto(EMsg.ServiceMethodResponse)
    msg.header.jobid_target, msg.header.target_job_name = request.header.jobid_source, name
    msg.header.eresult = result if isinstance(result, int) else EResult[result]
    msg.body = get_um(name, response=True)()
    if name == "Player.IgnoreFriend#1":
        msg.body.friend_relationship = 5
    if name == "Authentication.GenerateAccessTokenForApp#1" and result == "OK":
        claims = json.dumps({"exp": now() + scenario.get("access_time", 86400)}).encode()
        web_token = "access%d.%s.x" % (report["access_tokens"], urlsafe_b64encode(claims).decode().rstrip("="))
        msg.body.access_token = web_token
    connection.send(msg)


def trade_invite(steam_id):
    trade = MsgProto(EMsg.EconTrading_InitiateTradeProposed)
    trade.body = get_cmsg(EMsg.EconTrading_InitiateTradeRequest)()
    trade.body.trade_request_id, trade.body.other_steamid = steam_id % 1000, steam_id
    return trade


def trade_notification(count):
    msg = MsgProto(EMsg.ClientUserNotifications)
    msg.body.notifications.add(user_notification_type=1, count=count)
    return msg


def send_other_invites(connection, friend):
    trade = trade_invite(friend)
    offers = trade_notification(3)
    chat = MsgProto(EMsg.ClientChatInvite)
    chat.body.steam_id_invited, chat.body.steam_id_patron = OWN_ID, friend
    game = MsgProto(EMsg.ClientFriendMsgIncoming)
    game.body.steamid_from, game.body.chat_entry_type, game.body.message = friend, 3, b"game invite"
    lobby = MsgProto(EMsg.ClientInviteToGame)
    lobby.body.steam_id_dest, lobby.body.steam_id_src, lobby.body.connect_string = OWN_ID, friend, "+connect test"
    for msg in (trade, offers, chat, game, lobby):
        connection.send(msg)


def after_login(connection, step):
    global offline_until
    try:
        for steam_id, _ in step.get("befriend", []):
            while ["remove", steam_id] not in report["events"]:
                real_sleep(0.01)
            real_sleep(0.05)
            change_relation(connection, steam_id, FRIEND)
        for steam_id, _ in step.get("own_invites", []):
            real_sleep(0.05)
            change_relation(connection, steam_id, FRIEND)
        if "other_invites" in step:
            send_other_invites(connection, step["other_invites"])
        for steam_id in step.get("trade_invites", []):
            connection.send(trade_invite(steam_id))
        if "trade_news" in step:
            real_sleep(step["trade_news"] / speed)
            connection.send(trade_notification(1))
        if "kick" in step:
            real_sleep(step["kick"] / speed)
            msg = MsgProto(EMsg.ClientLoggedOff)
            msg.body.eresult = EResult[step["reason"]]
            connection.send(msg)
            real_sleep(0.05)
            connection.close()
        elif "drop" in step:
            real_sleep(step["drop"] / speed)
            offline_until = now() + step.get("offline", 0)
            connection.close()
    except OSError:
        pass


def answer_login(connection, step, body):
    token_is_known = body.access_token in tokens or body.access_token and scenario.get("any_token")
    known = body.account_name == "username" and token_is_known and not body.password
    result = EResult[step.get("logon", "OK" if known else "InvalidPassword")]
    report["logons"].append([result.name, round(now() - start)])
    if "late" in step:
        real_sleep(step["late"] / 10 * patience)

    msg = MsgProto(EMsg.ClientLogOnResponse)
    msg.header.steamid, msg.header.client_sessionid = OWN_ID, 1
    msg.body.eresult, msg.body.heartbeat_seconds = result, 9
    if result != EResult.OK:
        connection.refuse(msg)
        return

    connection.send(msg)
    if "ping" in step:
        connection.send_frame(9, b"still there?")
    for steam_id in step.get("withdrawn_before", []):
        relations.pop(steam_id, None)
    for key, relation in (("friends", FRIEND), ("invites", PENDING), ("own_invites", INVITED_BY_US)):
        for steam_id, name in step.get(key, []):
            names[steam_id] = name
            relations.setdefault(steam_id, relation)
            if key == "invites":
                strangers.add(steam_id)
    groups = [(group, PENDING) for group in step.get("group_invites", [])]
    send_relations(connection, False, *relations.items(), *groups)
    for steam_id in step.get("withdraw", []):
        change_relation(connection, steam_id, 0)
    for steam_id in step.get("accepted_elsewhere", []):
        change_relation(connection, steam_id, FRIEND)
    gevent.spawn(after_login, connection, step)


def answer_add(connection, steam_id, result, job):
    # Steam needs a moment, messages are refused until then.
    real_sleep(3 / speed)
    try:
        if cut(connection, "add_lost"):
            return
        relation = FRIEND if relations.get(steam_id) in (PENDING, FRIEND) else INVITED_BY_US
        if result == EResult.OK:
            relations[steam_id] = relation
            if relation == INVITED_BY_US:
                report["outgoing"].append(steam_id)
        if cut(connection, "add"):
            return
        msg = MsgProto(EMsg.ClientAddFriendResponse)
        msg.header.jobid_target = job
        msg.body.eresult, msg.body.steam_id_added = result, steam_id
        connection.send(msg)
        if result == EResult.OK:
            change_relation(connection, steam_id, relation)
        if scenario.get("trades_when_accepted"):
            connection.send(trade_invite(steam_id))
    except OSError:
        pass


def answer(connection, step, msg):
    if msg.msg.name not in report["sent"]:
        report["sent"].append(msg.msg.name)

    if msg.msg == EMsg.ClientLogon:
        answer_login(connection, step, msg.body)

    elif msg.msg == EMsg.ClientChangeStatus:
        report["status"] = msg.body.persona_state

    elif msg.msg == EMsg.ClientRequestFriendData:
        reply = MsgProto(EMsg.ClientPersonaState)
        for steam_id in msg.body.friends:
            reply.body.friends.add(friendid=steam_id, player_name=names.get(steam_id, ""), persona_state=1)
        connection.send(reply)

    elif msg.msg == EMsg.ClientAddFriend:
        report["events"].append(["add", msg.body.steamid_to_add])
        gevent.spawn(answer_add, connection, msg.body.steamid_to_add, EResult[scenario.get("add_result", "OK")],
                     msg.header.jobid_source)

    elif msg.msg == EMsg.ClientRemoveFriend:
        report["events"].append(["remove", msg.body.friendid])
        relations.pop(msg.body.friendid, None)
        if not cut(connection, "remove"):
            change_relation(connection, msg.body.friendid, 0)

    elif msg.msg == EMsg.EconTrading_InitiateTradeResponse:
        # A forgotten answer would be 0, which means yes.
        assert msg.body.HasField("response") and msg.body.response == 1, "the program accepted a trade"
        report["events"].append(["no trade", msg.body.other_steamid, msg.body.trade_request_id])

    elif msg.msg == EMsg.ServiceMethodCallFromClient:
        name = msg.header.target_job_name
        body = get_um(name)()
        body.ParseFromString(msg.payload)
        if name == "Authentication.GenerateAccessTokenForApp#1":
            assert body.refresh_token in tokens and body.steamid == OWN_ID, body
            report["access_tokens"] += 1
            service_reply(connection, msg, scenario.get("access_result", "OK"))
            return
        if name == "Player.IgnoreFriend#1":
            report["events"].append(["unblock" if body.unignore else "block", body.steamid])
            service_reply(connection, msg, scenario.get("block_result", "OK"))
            return
        assert name == "FriendMessages.SendMessage#1", name
        report["events"].append(["message", body.steamid, body.message, body.chat_entry_type])
        allowed = relations.get(body.steamid) == FRIEND
        result = scenario.get("message_result", "OK" if allowed else "AccessDenied")
        if result == "OK":
            report["delivered"].append([body.steamid, body.message])
        if not cut(connection, "message") and result != "none":
            service_reply(connection, msg, result)


def serve(sock, address):
    step = steps[min(report["connections"], len(steps) - 1)]
    report["connections"] += 1
    connection = Connection(sock)
    connections.append(connection)
    try:
        while step.get("no_handshake"):
            connection.read(1)
        connection.accept()
        hello = struct.pack("<II", 9805 | 0x80000000, 0) + b"\x08\xac\x80\x04"
        assert connection.read_frame() == (2, hello), "ClientHello has to come first"
        while step.get("silent"):
            connection.read_frame()
        while True:
            answer(connection, step, connection.read_message())
    except OSError:
        pass
    except Exception as e:
        report["errors"].append(repr(e))


# Windows, the widgets are real but never shown
def fill(field, text):
    field.delete(0, "end")
    field.insert(0, text)


def fake_turn_to(form, page, *args, **kwargs):
    """Writes down what the login window says and answers with the next part of the scenario."""
    real_turn_to(form, page, *args, **kwargs)
    note = form.note.cget("text")
    report["form"].append(note if page == form.account or note else form.instructions.cget("text"))
    report["hidden"] = form.fields[1].cget("show") == "*" and not form.fields[1].get()
    if scenario.get("form") and not form.button.instate(["disabled"]):
        windows.root.after(10, answer_form, form, scenario["form"].pop(0))


def answer_form(form, answer):
    if answer is None:
        form.close()
        return
    fields = form.fields if form.page == form.account else [form.code]
    for field, text in zip(fields, answer, strict=True):
        fill(field, text)
    form.button.invoke()


def fake_open_settings(*args):
    real_open_settings(*args)
    windows.root.after(10, use_settings, windows.settings, scenario["settings"].pop(0))


def use_settings(window, changes):
    """Changes the settings like a person would and presses a button."""
    if "message" in changes:
        fill(window.message, changes["message"])
    if "people" in changes:
        window.people.delete("1.0", "end")
        window.people.insert("1.0", changes["people"])
    for name in ("reject_from", "decline_trades"):
        if name in changes:
            next(widget for widget in descendants(window.top) if widget.winfo_class() == "TRadiobutton" and (
                 str(widget.cget("variable")), str(widget.cget("value"))) == (name, changes[name])).invoke()
    for name in ("block", "online", "autostart", "notify", "updates", "vac", "private", "level"):
        if name in changes and changes[name] != window.checked(name):
            next(widget for widget in descendants(window.top) if widget.winfo_class() == "TCheckbutton"
                 and str(widget.cget("variable")) == name).invoke()
    if "limit" in changes:
        fill(window.limit, changes["limit"])
    if "min_level" in changes:
        fill(window.level, changes["min_level"])
    for line in changes.get("tick", []):
        window.tick(line)
    report["ticks"] = {line: skin.boxes[window.tree.instate(["!disabled"])].index(
        next(image for image in skin.images if str(image) == str(window.tree.item(line, "image")[0])))
        for line in (*window.tree.get_children(), "TR", "DE")}
    report["can_tick"] = [widget.instate(["!disabled"]) for widget in (*window.accounts, window.level, window.tree)]
    report["settings"].append([window.message.get(), window.people.get("1.0", "end-1c"), window.limit.get(),
                               window.limit.instate(["!disabled"]), window.checked("online"), window.checked("autostart")])
    buttons = {widget.cget("text"): widget for widget in descendants(window.top) if widget.winfo_class() == "TButton"}
    if changes.get("press", "Save"):
        buttons[changes.get("press", "Save")].invoke()
    if window.top.winfo_exists():
        report["problem"], report["hint"] = window.problem.cget("text"), window.hint.cget("text")
        report["tab"] = window.tabs.tab(window.tabs.select(), "text")


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def fake_show(window, over=None):
    report["windows"].append(window.top.title())
    real_show(window, over)


def fake_question(window, text, button=None, action=None):
    """Writes down problems, real questions get the next answer of the scenario."""
    real_question(window, text, button, action)
    report["questions" if action else "problems"].append(text)
    buttons = {widget.cget("text"): widget for widget in descendants(window.top) if widget.winfo_class() == "TButton"}
    answer = buttons[scenario["answers"].pop(0) if action else "OK"]
    windows.root.after(10, answer.invoke)


def use_main_window():
    """Selects people in the main window and presses buttons like a person would."""
    for step in scenario["main"]:
        while len(report["events"]) < step.get("events", 0) or not (
                windows.main_window and (windows.main_window.seen or step.get("closed"))):
            real_sleep(0.005)
        real_sleep(step.get("after", 0.7 * patience))
        windows.run(press, windows.main_window, step)
        real_sleep(0.7 * patience)
        windows.run(note_main_window, windows.main_window)
        real_sleep(0.1 * patience)


def press(window, step):
    if "search" in step:
        fill(window.search, step["search"])
        window.search_changed()
    if "select" in step:
        one = isinstance(step["select"], str)
        lines = [line for line in window.list.get_children()
                 if window.list.set(line, "name") in ([step["select"]] if one else step["select"])]
        window.list.selection_set(lines[:1] if one else lines)
        window.update_actions()
    if "press" in step:
        next(widget for widget in descendants(window.top) if widget.winfo_class() == "TButton"
             and widget.cget("text") == step["press"]).invoke()
    if step.get("close"):
        window.close()


def note_main_window(window):
    report["main"].append({
        "rows": [[window.list.set(line, "name"), window.list.set(line, "result")] for line in window.list.get_children()],
        "times": [window.list.set(line, "time") for line in window.list.get_children()],
        "countries": [window.list.set(line, "country") for line in window.list.get_children()],
        "selected": window.person()[2], "status": window.status.cget("text"), "totals": window.totals.cget("text"),
        "empty": window.empty.cget("text") if window.empty.winfo_manager() else "",
        "update": window.get_update.cget("text") if window.get_update.winfo_manager() else "",
        "buttons": {button.cget("text"): not button.instate(["disabled"]) for button in window.actions}})


# Tray icon, nothing appears on the screen
def fake_notify(operation, data):
    data = data._obj
    if data.uFlags & 16:
        report["told"].append([data.szInfoTitle, data.szInfo])
    else:
        report["icon"].append([("add", "modify", "delete")[operation], data.szTip])
    window.update(handle=data.hWnd, message=data.uCallbackMessage)
    return 1


def slow_icon(icon):
    time.sleep(scenario.get("slow_icon", 0) * patience)
    real_icon(icon)


def fake_popup(menu, flags, x, y, reserved, handle, rect):
    """Reads the menu and chooses the next item of the scenario instead of showing it."""
    user32, text = ctypes.windll.user32, ctypes.create_unicode_buffer(200)
    menu, by_position, items = wintypes.HMENU(menu), 0x400, {}
    for position in range(user32.GetMenuItemCount(menu)):
        user32.GetMenuStringW(menu, position, text, 200, by_position)
        items[text.value] = user32.GetMenuItemID(menu, position)
    report["menus"].append(list(items))
    wanted = clicks.pop(0)
    if wanted in items:
        post_message(0x111, items[wanted])
    return 1


def post_message(message, wparam=0, lparam=0):
    ctypes.windll.user32.PostMessageW(wintypes.HWND(window["handle"]), wintypes.UINT(message),
                                      wintypes.WPARAM(wparam), wintypes.LPARAM(lparam))


def click():
    for step in scenario["clicks"]:
        while len(report["events"]) < step.get("events", 0) or not (
                step.get("offline") or "OK" in [name for name, _ in report["logons"]]):
            real_sleep(0.005)
        real_sleep(step.get("after", 0.2 * patience))
        if "broadcast" in step:
            post_message(ctypes.windll.user32.RegisterWindowMessageW(step["broadcast"]))
        elif step.get("left") or step.get("notification"):
            post_message(window["message"], lparam=0x202 if step.get("left") else 0x405)
        else:
            clicks.append(step["item"])
            post_message(window["message"], lparam=0x205)
        real_sleep(0.3 * patience)
        report["registry"] = dict(registry)


class FakeRegistry:
    HKEY_CURRENT_USER, REG_SZ = "HKCU", 1

    class OpenKey:
        def __init__(self, root, path):
            assert (root, path) == ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"), (root, path)

        def __enter__(self):
            return self

        def __exit__(self, *error):
            pass

    CreateKey = OpenKey

    def QueryValueEx(self, key, name):
        if name not in registry:
            raise FileNotFoundError(name)
        return registry[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):
        registry[name] = value

    def DeleteValue(self, key, name):
        del registry[name]


def fake_exit(code):
    finish("exit" if code == 0 else "exit code %s" % code)


gevent.sleep, EventEmitter.wait_event, time.time = fast_sleep, fast_wait, now
webapi.get = webapi.post = web_api
requests.get, requests.post = website, answer_trade_offer
os._exit, os.startfile = fake_exit, lambda path: report["opened"].append(os.path.basename(path))
tkinter.Wm.deiconify = tkinter.Misc.grab_set = lambda window: None
ctypes.windll.user32.MessageBoxW = lambda window, text, *args: report["problems"].append(text)
if scenario.get("without_message_module"):
    sys.modules["steam.protobufs.steammessages_friendmessages_pb2"] = None

sys.path.insert(0, FOLDER)
import skin
import steam_login
import steam_socket
import trades
import tray
import updates
import windows

steam_socket.URL, steam_socket.TIMEOUT = "ws://{}:{}/cmsocket/", patience
real_turn_to, real_open_settings, real_show = windows.Login.turn_to, windows.open_settings, windows.Window.show
windows.Login.turn_to, windows.open_settings, windows.Window.show = fake_turn_to, fake_open_settings, fake_show
real_question, windows.Question.__init__ = windows.Question.__init__, fake_question
trades.PAUSE = trades.PAUSE / speed if "poll" in scenario else 1e6
tray.winreg = FakeRegistry()
tray.shell32.Shell_NotifyIconW = (lambda *args: 0) if scenario.get("no_tray") else fake_notify
tray.user32.TrackPopupMenu = fake_popup
real_icon, tray.Icon.run = tray.Icon.run, slow_icon
tray.user32.SetForegroundWindow = lambda handle: 1

folder = os.getcwd()
os.chdir(FOLDER)
if scenario.get("saved_login", True):
    steam_login.save(scenario.get("saved_for", "username"), new_token(scenario.get("days", 200)))
else:
    tokens.add(steam_login.load("username"))
os.chdir(folder)

server = StreamServer(("127.0.0.1", 0), serve)
server.start()
gevent.spawn(finish_when_done)
if "clicks" in scenario:
    gevent.spawn(click)
if "main" in scenario:
    gevent.spawn(use_main_window)
threading.Thread(target=give_up, daemon=True).start()
if "ctrl_c" in scenario:
    # gevent loses it when it arrives at a bad moment, people press it again then.
    for number in range(4):
        timer = threading.Timer((scenario["ctrl_c"] + number / 2) * patience, signal.raise_signal, (signal.SIGINT,))
        timer.daemon = True
        timer.start()

sys.argv = sys.argv[1:]
runpy.run_path(APP, run_name="__main__")
