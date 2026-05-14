import secrets
import time

import requests
from steam.core.msg import MsgProto, get_cmsg
from steam.enums import EResult
from steam.enums.emsg import EMsg

import steam_login

OFFERS = "https://api.steampowered.com/IEconService/GetTradeOffers/v1/"
DECLINE = "https://steamcommunity.com/tradeoffer/{}/decline"
FIRST_STEAM_ID = 76561197960265728
ACTIVE = 2
# Steam takes 0 and a missing answer to a trade invite as yes.
NO = 1
PAUSE = 15 * 60

access_token = ""

def log_in(client, token):
    """Trade offers are only on the website, which needs a short-lived token of its own."""
    # Loaded by name, so PyInstaller only finds it here.
    import steam.protobufs.steammessages_auth_pb2

    global access_token
    if not access_token or steam_login.expires(access_token) < time.time() + 300:
        reply = client.send_um_and_wait("Authentication.GenerateAccessTokenForApp#1",
                                        {"refresh_token": token, "steamid": client.steam_id}, timeout=10)
        access_token = reply.body.access_token if reply and reply.header.eresult == EResult.OK else ""
    return bool(access_token)

def log_out():
    global access_token
    access_token = ""

def read_offers():
    """Returns the number and the sender of every offer that is waiting for an answer."""
    reply = requests.get(OFFERS, timeout=10, params={
        "access_token": access_token, "get_received_offers": 1, "active_only": 1,
        # Steam adds offers that are over otherwise.
        "time_historical_cutoff": 0xFFFFFFFF})
    if reply.status_code in (401, 403):
        log_out()
    reply.raise_for_status()
    offers = reply.json()["response"].get("trade_offers_received", [])
    return [(offer["tradeofferid"], FIRST_STEAM_ID + offer["accountid_other"]) for offer in offers
            if offer["trade_offer_state"] == ACTIVE and not offer["is_our_offer"]]

def decline_offer(offer, own_steam_id):
    session = secrets.token_hex(12)
    cookies = {"sessionid": session, "steamLoginSecure": f"{int(own_steam_id)}%7C%7C{access_token}"}
    reply = requests.post(DECLINE.format(offer), data={"sessionid": session}, cookies=cookies, timeout=10,
                          allow_redirects=False)
    return reply.status_code == 200

def read_invite(msg):
    """The library knows this message only under the name of the request."""
    invite = get_cmsg(EMsg.EconTrading_InitiateTradeRequest)()
    invite.ParseFromString(msg.payload)
    return invite

def decline_invite(client, invite):
    answer = MsgProto(EMsg.EconTrading_InitiateTradeResponse)
    answer.body.trade_request_id, answer.body.other_steamid = invite.trade_request_id, invite.other_steamid
    answer.body.response = NO
    client.send(answer)
