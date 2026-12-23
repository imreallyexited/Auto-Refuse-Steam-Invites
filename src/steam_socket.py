import certifi
import requests
import websocket
from steam import webapi
from steam.core.connection import Connection

URL = "wss://{}:{}/cmsocket/"
TIMEOUT = 10
# ClientHello with protocol version 65580, the library does not know this message.
HELLO = bytes.fromhex("4d260080 00000000 08ac8004")

class Socket(websocket.WebSocket):
    # The normal close() waits for an answer from the server.
    close = websocket.WebSocket.shutdown

# Steam refuses logins over TCP, which is all the library supports.
class WebSocketConnection(Connection):
    @property
    def local_address(self):
        return self.socket.sock.getsockname()[0]

    def _new_socket(self):
        self.socket = Socket(sslopt={"ca_certs": certifi.where()}, enable_multithread=False)

    def _connect(self, server):
        try:
            self.socket.connect(URL.format(*server), timeout=TIMEOUT)
            self.socket.settimeout(None)
        except websocket.WebSocketException as e:
            raise OSError(e)

    def _reader_loop(self):
        try:
            while message := self.socket.recv():
                self.recv_queue.put(message)
        except (OSError, websocket.WebSocketException):
            pass
        # disconnect() would drop the messages that were not handled yet.
        self.recv_queue.put(StopIteration)

    def _writer_loop(self):
        try:
            while True:
                self.socket.send_binary(self.send_queue.get())
        except (OSError, websocket.WebSocketException):
            self.recv_queue.put(StopIteration)

def connect(client):
    client.disconnect()
    try:
        reply = webapi.get("ISteamDirectory", "GetCMListForConnect", 1,
                           params={"cellid": 0, "cmtype": "websockets", "http_timeout": TIMEOUT})
        servers = [server["endpoint"].split(":") for server in reply["response"]["serverlist"]]
    except (requests.RequestException, KeyError):
        return False

    # The library crashes once every server it knows is marked bad.
    client.cm_servers.clear()
    client.cm_servers.merge_list((host, int(port)) for host, port in servers)
    if not client.connect(retry=3):
        return False
    client.channel_secured = True
    client.connection.put_message(HELLO)
    return True
