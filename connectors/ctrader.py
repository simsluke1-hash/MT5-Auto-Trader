"""cTrader Open API demo OAuth + account-authentication bootstrap.

This module deliberately does not place, amend or close orders. It establishes
an authenticated DEMO session only; execution is a separate gated milestone.
"""
from __future__ import annotations
import threading
import urllib.parse
import urllib.request
import json
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, HTTPServer


def decode_trendbar(bar, digits=5):
    """Decode cTrader's relative-price OHLC representation into real prices."""
    low_raw = int(bar.low)
    return {
        "time_ms": int(bar.utcTimestampInMinutes) * 60_000,
        "open": round((low_raw + int(bar.deltaOpen)) / 100000.0, int(digits)),
        "high": round((low_raw + int(bar.deltaHigh)) / 100000.0, int(digits)),
        "low": round(low_raw / 100000.0, int(digits)),
        "close": round((low_raw + int(bar.deltaClose)) / 100000.0, int(digits)),
        "volume": int(getattr(bar, "volume", 0)),
        "source": "cTrader DEMO historical OHLC",
    }


def unwrap_trendbar_response(response, expected_type, protobuf_extract):
    """Unwrap the OpenApiPy ProtoMessage envelope into its typed payload.

    OpenApiPy's Client.send Deferred callback supplies the transport
    ProtoMessage. The payload-specific protobuf object is obtained with
    Protobuf.extract(), as in the SDK's general message callback.
    """
    decoded = response
    if not isinstance(decoded, expected_type):
        try:
            decoded = protobuf_extract(response)
        except Exception as exc:
            raise RuntimeError(
                f"Could not decode cTrader historical response ({type(response).__name__}): {exc}"
            ) from exc

    if isinstance(decoded, expected_type):
        return decoded

    # Surface an actual cTrader API error with its useful details instead of
    # reporting only the generic ProtoMessage envelope class.
    error_code = getattr(decoded, "errorCode", None)
    description = getattr(decoded, "description", None)
    if error_code or description:
        detail = ": ".join(str(x) for x in (error_code, description) if x)
        raise RuntimeError(f"cTrader rejected historical-data request: {detail}")

    raise RuntimeError(
        f"Unexpected cTrader history payload after decoding: {type(decoded).__name__}; "
        f"expected {expected_type.__name__}."
    )

REDIRECT_URI = "http://127.0.0.1:8765/callback"
TOKEN_URL = "https://openapi.ctrader.com/apps/token"
AUTHORIZE_URL = "https://id.ctrader.com/my/settings/openapi/grantingaccess/"

class OAuthCallbackServer:
    def __init__(self, host="127.0.0.1", port=8765):
        self.code = None
        self.error = None
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                owner.code = (qs.get("code") or [None])[0]
                owner.error = (qs.get("error_description") or qs.get("error") or [None])[0]
                body = (b"<html><body><h2>MT5 Auto Trader</h2><p>Authorisation received. You can close this tab and return to the app.</p></body></html>" if owner.code else b"<html><body><h2>Authorisation was not completed.</h2><p>Return to MT5 Auto Trader.</p></body></html>")
                self.send_response(200 if owner.code else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
            def log_message(self, *_):
                pass
        self.server = HTTPServer((host, port), Handler)
        self.server.timeout = 0.5
        self.thread = threading.Thread(target=self._serve, daemon=True)
    def _serve(self):
        while self.code is None and self.error is None:
            self.server.handle_request()
    def start(self): self.thread.start()
    def wait(self, timeout=180):
        self.thread.join(timeout)
        self.server.server_close()
        if self.code is None:
            raise TimeoutError(self.error or "No cTrader authorisation response received within 3 minutes.")
        return self.code


def build_authorize_url(client_id: str, scope="accounts") -> str:
    params = {"client_id": client_id, "redirect_uri": REDIRECT_URI, "scope": scope, "product": "web"}
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)


def exchange_code(client_id: str, client_secret: str, code: str) -> dict:
    params = {"grant_type": "authorization_code", "code": code,
              "redirect_uri": REDIRECT_URI, "client_id": client_id,
              "client_secret": client_secret}
    req = urllib.request.Request(TOKEN_URL + "?" + urllib.parse.urlencode(params), headers={"Accept":"application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not data.get("accessToken"):
        raise RuntimeError(data.get("description") or data.get("errorCode") or "cTrader did not return an access token.")
    return data


class DemoApiSession:
    """Authenticated cTrader DEMO session with read-only live spot subscriptions."""
    WATCHLIST = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY")

    def __init__(self, client_id, client_secret, access_token, status_callback, quote_callback=None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.access_token = access_token
        self.status = status_callback
        self.quote_callback = quote_callback or (lambda quote: None)
        self._thread = None
        self.account_id = None
        self.symbols = {}
        self.latest = {}
        self._seen_spot_symbols = set()
        self.symbol_digits = {}
        self._client = None
        self._reactor = None
        self._trendbar_period_enum = None

    @staticmethod
    def _normalise_symbol(name):
        return "".join(ch for ch in name.upper() if ch.isalnum())

    def start(self):
        self._thread = threading.Thread(target=self._run_reactor, daemon=True)
        self._thread.start()

    def _run_reactor(self):
        try:
            from ctrader_open_api import Client, Protobuf, TcpProtocol, EndPoints
            from ctrader_open_api.messages.OpenApiCommonMessages_pb2 import ProtoHeartbeatEvent
            from ctrader_open_api.messages.OpenApiMessages_pb2 import (
                ProtoOAApplicationAuthReq, ProtoOAApplicationAuthRes,
                ProtoOAGetAccountListByAccessTokenReq, ProtoOAGetAccountListByAccessTokenRes,
                ProtoOAAccountAuthReq, ProtoOAAccountAuthRes, ProtoOAErrorRes,
                ProtoOASymbolsListReq, ProtoOASymbolsListRes,
                ProtoOASubscribeSpotsReq, ProtoOASpotEvent,
                ProtoOAGetTrendbarsReq, ProtoOAGetTrendbarsRes,
            )
            from ctrader_open_api.messages.OpenApiModelMessages_pb2 import ProtoOATrendbarPeriod
            from twisted.internet import reactor

            self._trendbar_period_enum = ProtoOATrendbarPeriod
            client = Client(EndPoints.PROTOBUF_DEMO_HOST, EndPoints.PROTOBUF_PORT, TcpProtocol)
            state = {"account_id": None}
            self._client = client
            self._reactor = reactor
            self._trendbar_request_type = ProtoOAGetTrendbarsReq
            self._trendbar_response_type = ProtoOAGetTrendbarsRes

            def on_error(stage):
                def _report(failure):
                    try:
                        detail = failure.getErrorMessage()
                    except Exception:
                        detail = str(failure)
                    self.status(f"CONNECTION ERROR during {stage}: {detail}. Check the Activity log for the stage; no trades have been placed.")
                    return None
                return _report

            def send_request(connection, request, stage, timeout=25):
                # OpenApiPy defaults response Deferreds to only 5 seconds.
                # OAuth/account discovery can exceed that on a slow connection.
                deferred = connection.send(request, responseTimeoutInSeconds=timeout)
                deferred.addErrback(on_error(stage))
                return deferred

            def send_heartbeat():
                """Send a one-way heartbeat without creating a response Deferred.

                cTrader heartbeats are events, not request/response calls. The
                OpenApiPy Client.send() method always creates a Deferred and
                waits for a correlated response; the proxy does not return one
                for a heartbeat, so using Client.send() here causes a false
                Twisted TimeoutError every 5/20 seconds. Send through the
                connected protocol with no clientMsgId instead.
                """
                if not getattr(client, "isConnected", False):
                    return
                try:
                    protocol_deferred = client.whenConnected(failAfterFailures=1)
                    def _write_heartbeat(protocol):
                        protocol.send(ProtoHeartbeatEvent(), clientMsgId=None,
                                      isCanceled=lambda: False)
                    protocol_deferred.addCallback(_write_heartbeat)
                    protocol_deferred.addErrback(on_error("heartbeat transport"))
                except Exception as exc:
                    self.status(f"HEARTBEAT SEND ERROR: {exc}")
                finally:
                    reactor.callLater(10, send_heartbeat)

            def connected(c):
                self.status("Connected to cTrader DEMO gateway; authorising application…")
                reactor.callLater(10, send_heartbeat)
                req = ProtoOAApplicationAuthReq()
                req.clientId = self.client_id
                req.clientSecret = self.client_secret
                self.status("TCP connected; sending application-authentication request…")
                send_request(c, req, "application authentication")

            def disconnected(c, reason):
                self.status("DISCONNECTED from cTrader DEMO: " + str(reason))

            def on_message(c, raw):
                msg = Protobuf.extract(raw)
                if isinstance(msg, ProtoOAApplicationAuthRes):
                    self.status("Application authorised; retrieving demo accounts…")
                    req = ProtoOAGetAccountListByAccessTokenReq()
                    req.accessToken = self.access_token
                    send_request(c, req, "demo-account discovery")

                elif isinstance(msg, ProtoOAGetAccountListByAccessTokenRes):
                    accounts = [a for a in msg.ctidTraderAccount if not a.isLive]
                    if not accounts:
                        self.status("No demo accounts returned. Re-authorise and grant access to the demo account.")
                        return
                    account = accounts[0]
                    req = ProtoOAAccountAuthReq()
                    req.ctidTraderAccountId = account.ctidTraderAccountId
                    req.accessToken = self.access_token
                    send_request(c, req, "demo-account authentication")
                    self.status(f"Demo account found ({account.ctidTraderAccountId}); authenticating…")

                elif isinstance(msg, ProtoOAAccountAuthRes):
                    self.account_id = int(msg.ctidTraderAccountId)
                    state["account_id"] = self.account_id
                    self.status(f"CONNECTED — cTrader DEMO account {self.account_id} authenticated. Loading available symbols…")
                    req = ProtoOASymbolsListReq()
                    req.ctidTraderAccountId = self.account_id
                    send_request(c, req, "symbol-list retrieval")

                elif isinstance(msg, ProtoOASymbolsListRes):
                    wanted = set(self.WATCHLIST)
                    found = {}
                    for symbol in msg.symbol:
                        key = self._normalise_symbol(symbol.symbolName)
                        if key in wanted and getattr(symbol, "enabled", True):
                            found[key] = int(symbol.symbolId)
                            self.symbol_digits[key] = int(getattr(symbol, "digits", 5))
                    self.symbols = found
                    missing = sorted(wanted - set(found))
                    if not found:
                        self.status("Account connected, but none of the requested watchlist symbols are available. Check symbol names in this account.")
                        return
                    req = ProtoOASubscribeSpotsReq()
                    req.ctidTraderAccountId = self.account_id
                    req.symbolId.extend(found.values())
                    req.subscribeToSpotTimestamp = True
                    send_request(c, req, "live-price subscription")
                    msg_text = "Spot subscription queued for " + ", ".join(found.keys()) + "; waiting for initial snapshots"
                    if missing:
                        msg_text += "; unavailable: " + ", ".join(missing)
                    self.status(msg_text)

                elif isinstance(msg, ProtoOASpotEvent):
                    symbol_id = int(msg.symbolId)
                    name = next((n for n, sid in self.symbols.items() if sid == symbol_id), None)
                    if not name:
                        return
                    # cTrader Open API spot values are represented in 1/100000 price units.
                    quote = self.latest.setdefault(name, {"symbol": name, "bid": None, "ask": None, "timestamp": None})
                    # cTrader explicitly sends one initial snapshot after subscription,
                    # including closing prices while the market is closed. Only subsequent
                    # events are classified as post-snapshot market updates.
                    initial_snapshot = name not in self._seen_spot_symbols
                    self._seen_spot_symbols.add(name)
                    if msg.HasField("bid"):
                        quote["bid"] = int(msg.bid) / 100000.0
                    if msg.HasField("ask"):
                        quote["ask"] = int(msg.ask) / 100000.0
                    if msg.HasField("timestamp"):
                        quote["timestamp"] = int(msg.timestamp)
                    quote["event_kind"] = "initial_snapshot" if initial_snapshot else "market_update"
                    self.quote_callback(dict(quote))

                elif isinstance(msg, ProtoOAErrorRes):
                    self.status(f"cTrader API error {getattr(msg, 'errorCode', '')}: {getattr(msg, 'description', '')}")

            client.setConnectedCallback(connected)
            client.setDisconnectedCallback(disconnected)
            client.setMessageReceivedCallback(on_message)
            client.startService()
            if not reactor.running:
                reactor.run(installSignalHandlers=False)
        except Exception as exc:
            self.status("ERROR starting cTrader API session: " + str(exc))


    def request_trendbars(self, symbol: str, period: str, from_ms: int, to_ms: int, count: int = 1000) -> Future:
        """Request a single historical OHLC page on the existing cTrader reactor.

        The returned Future completes with decoded, chronological candles. This
        reuses the already authenticated DEMO session; no new TCP reactor is
        started and no order/trading permission is required.
        """
        future = Future()
        if period not in {"M1", "M5", "M15", "H1", "H4", "D1"}:
            future.set_exception(ValueError(f"Unsupported history timeframe: {period}"))
            return future
        if int(from_ms) < 0 or int(to_ms) <= int(from_ms):
            future.set_exception(ValueError("Historical request timestamps are invalid."))
            return future
        if not self._reactor or not self._client or not self.account_id:
            future.set_exception(RuntimeError("The cTrader demo session is not ready for historical requests."))
            return future

        def _send():
            try:
                symbol_id = self.symbols.get(symbol)
                if not symbol_id:
                    raise RuntimeError(f"Symbol {symbol} is not available in the authenticated cTrader account.")
                request = self._trendbar_request_type()
                request.ctidTraderAccountId = int(self.account_id)
                request.symbolId = int(symbol_id)
                request.period = self._trendbar_period_enum.Value(period)
                request.fromTimestamp = int(from_ms)
                request.toTimestamp = int(to_ms)
                request.count = max(1, min(int(count), 1000))
                deferred = self._client.send(request, responseTimeoutInSeconds=45)

                def _success(response):
                    try:
                        # Client.send() resolves with the transport ProtoMessage
                        # envelope, not the typed payload. Decode it before
                        # checking for ProtoOAGetTrendbarsRes.
                        decoded = unwrap_trendbar_response(
                            response, self._trendbar_response_type, Protobuf.extract
                        )
                        digits = self.symbol_digits.get(symbol, 5)
                        bars = [decode_trendbar(bar, digits) for bar in decoded.trendbar]
                        bars.sort(key=lambda item: item["time_ms"])
                        future.set_result({"bars": bars, "has_more": bool(getattr(decoded, "hasMore", False))})
                    except Exception as exc:
                        if not future.done(): future.set_exception(exc)
                    return response

                def _failure(failure):
                    try: detail = failure.getErrorMessage()
                    except Exception: detail = str(failure)
                    if not future.done(): future.set_exception(RuntimeError(detail))
                    return None

                deferred.addCallbacks(_success, _failure)
            except Exception as exc:
                if not future.done(): future.set_exception(exc)

        try:
            self._reactor.callFromThread(_send)
        except Exception as exc:
            if not future.done(): future.set_exception(exc)
        return future
