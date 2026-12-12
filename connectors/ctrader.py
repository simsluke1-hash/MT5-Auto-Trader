"""cTrader Open API DEMO connection and guarded execution primitives.

All execution requests are restricted to a cTrader DEMO account and require an
OAuth token with the trading scope. Live accounts are rejected by every order
method. The application layer supplies additional risk and confirmation gates.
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


def build_authorize_url(client_id: str, scope="trading") -> str:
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
    """Authenticated cTrader DEMO session with spot data and guarded order operations.

    The transport is hard-pinned to the DEMO endpoint. Live-account tokens are
    rejected, and write methods require the cTrader trading scope plus account
    permissions.
    """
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
        self._protobuf_extract = None
        self.trading_permission = False
        self.is_demo = False
        self.is_limited_risk = False
        self.access_rights = None
        self.account_balance = None
        self.money_digits = 2
        self.deposit_asset_id = None
        self.last_order_error = None
        self.last_reconcile_monotonic = 0.0
        self.asset_names = {}
        self.symbol_metadata = {}
        self.symbols_by_id = {}
        self.latest_quotes_by_id = {}
        self.positions = []
        self.pending_orders = []
        self._subscribed_symbol_ids = set()
        self._requested_conversion_assets = set()
        self._pending_request_types = {}
        self._message_types = {}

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
                ProtoOATraderReq, ProtoOATraderRes,
                ProtoOAAssetListReq, ProtoOAAssetListRes,
                ProtoOASymbolByIdReq, ProtoOASymbolByIdRes,
                ProtoOASymbolsForConversionReq, ProtoOASymbolsForConversionRes,
                ProtoOAReconcileReq, ProtoOAReconcileRes,
                ProtoOANewOrderReq, ProtoOAExecutionEvent,
                ProtoOAAmendPositionSLTPReq, ProtoOAClosePositionReq,
                ProtoOAGetPositionUnrealizedPnLReq, ProtoOAGetPositionUnrealizedPnLRes,
                ProtoOAExpectedMarginReq, ProtoOAExpectedMarginRes,
                ProtoOATraderUpdatedEvent, ProtoOAOrderErrorEvent,
            )
            from ctrader_open_api.messages.OpenApiModelMessages_pb2 import (
                ProtoOATrendbarPeriod, ProtoOAOrderType, ProtoOATradeSide, ProtoOATimeInForce,
                ProtoOAClientPermissionScope,
            )
            from twisted.internet import reactor

            self._trendbar_period_enum = ProtoOATrendbarPeriod
            self._protobuf_extract = Protobuf.extract
            self._message_types = {
                "ProtoOATraderReq": ProtoOATraderReq,
                "ProtoOAAssetListReq": ProtoOAAssetListReq,
                "ProtoOASymbolByIdReq": ProtoOASymbolByIdReq,
                "ProtoOASymbolsForConversionReq": ProtoOASymbolsForConversionReq,
                "ProtoOAReconcileReq": ProtoOAReconcileReq,
                "ProtoOANewOrderReq": ProtoOANewOrderReq,
                "ProtoOAAmendPositionSLTPReq": ProtoOAAmendPositionSLTPReq,
                "ProtoOAClosePositionReq": ProtoOAClosePositionReq,
                "ProtoOAGetPositionUnrealizedPnLReq": ProtoOAGetPositionUnrealizedPnLReq,
                "ProtoOAExpectedMarginReq": ProtoOAExpectedMarginReq,
                "ProtoOAOrderType": ProtoOAOrderType,
                "ProtoOATradeSide": ProtoOATradeSide,
                "ProtoOATimeInForce": ProtoOATimeInForce,
            }
            self._expected_types = {
                "ProtoOATraderRes": ProtoOATraderRes,
                "ProtoOAAssetListRes": ProtoOAAssetListRes,
                "ProtoOASymbolByIdRes": ProtoOASymbolByIdRes,
                "ProtoOASymbolsForConversionRes": ProtoOASymbolsForConversionRes,
                "ProtoOAReconcileRes": ProtoOAReconcileRes,
                "ProtoOAExecutionEvent": ProtoOAExecutionEvent,
                "ProtoOAGetPositionUnrealizedPnLRes": ProtoOAGetPositionUnrealizedPnLRes,
                "ProtoOAExpectedMarginRes": ProtoOAExpectedMarginRes,
                "ProtoOAOrderErrorEvent": ProtoOAOrderErrorEvent,
            }
            self._permission_scope_enum = ProtoOAClientPermissionScope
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
                    self.trading_permission = int(getattr(msg, "permissionScope", 0)) == 1
                    if not accounts:
                        self.status("No cTrader DEMO accounts were granted. Live accounts are deliberately not supported by this build.")
                        return
                    account = accounts[0]
                    self.is_demo = not bool(getattr(account, "isLive", False))
                    req = ProtoOAAccountAuthReq()
                    req.ctidTraderAccountId = account.ctidTraderAccountId
                    req.accessToken = self.access_token
                    send_request(c, req, "demo-account authentication")
                    scope_text = "TRADING permission granted" if self.trading_permission else "READ-ONLY permission only; re-authorise with trading permission"
                    self.status(f"Demo account found ({account.ctidTraderAccountId}); {scope_text}; authenticating…")

                elif isinstance(msg, ProtoOAAccountAuthRes):
                    self.account_id = int(msg.ctidTraderAccountId)
                    state["account_id"] = self.account_id
                    self.status(f"CONNECTED — cTrader DEMO account {self.account_id} authenticated. Loading account, symbol and protection metadata…")
                    trader_req = ProtoOATraderReq(); trader_req.ctidTraderAccountId = self.account_id
                    send_request(c, trader_req, "demo trader details")
                    asset_req = ProtoOAAssetListReq(); asset_req.ctidTraderAccountId = self.account_id
                    send_request(c, asset_req, "deposit currency details")
                    req = ProtoOASymbolsListReq(); req.ctidTraderAccountId = self.account_id
                    send_request(c, req, "symbol-list retrieval")
                    reconcile = ProtoOAReconcileReq(); reconcile.ctidTraderAccountId = self.account_id
                    reconcile.returnProtectionOrders = True
                    send_request(c, reconcile, "initial position reconciliation")

                elif isinstance(msg, ProtoOATraderUpdatedEvent):
                    trader = msg.trader
                    self.money_digits = int(getattr(trader, "moneyDigits", self.money_digits))
                    self.account_balance = int(trader.balance) / (10 ** self.money_digits)
                    self.is_limited_risk = bool(getattr(trader, "isLimitedRisk", False))
                    self.access_rights = int(getattr(trader, "accessRights", -1))
                    self.status(f"Demo account balance updated: {self.account_balance:.2f}; accessRights={self.access_rights}.")

                elif isinstance(msg, ProtoOATraderRes):
                    trader = msg.trader
                    self.money_digits = int(getattr(trader, "moneyDigits", 2))
                    self.account_balance = int(trader.balance) / (10 ** self.money_digits)
                    self.deposit_asset_id = int(getattr(trader, "depositAssetId", 0))
                    self.is_limited_risk = bool(getattr(trader, "isLimitedRisk", False))
                    self.access_rights = int(getattr(trader, "accessRights", -1))
                    self.status(f"Demo account details loaded: balance {self.account_balance:.2f}; deposit asset id {self.deposit_asset_id}; limited-risk={self.is_limited_risk}; accessRights={self.access_rights}.")
                    self._request_conversion_chains(c)

                elif isinstance(msg, ProtoOAAssetListRes):
                    self.asset_names = {int(a.assetId): str(a.name) for a in msg.asset}
                    self.status("Account deposit currency metadata loaded: " + ", ".join(self.asset_names.values()))
                    self._request_conversion_chains(c)

                elif isinstance(msg, ProtoOASymbolsListRes):
                    wanted = set(self.WATCHLIST)
                    found = {}
                    for symbol in msg.symbol:
                        key = self._normalise_symbol(symbol.symbolName)
                        symbol_id = int(symbol.symbolId)
                        self.symbols_by_id[symbol_id] = key
                        if key in wanted and getattr(symbol, "enabled", True):
                            found[key] = symbol_id
                            self.symbol_digits[key] = int(getattr(symbol, "digits", 5))
                    self.symbols = found
                    missing = sorted(wanted - set(found))
                    if not found:
                        self.status("Account connected, but none of the requested watchlist symbols are available. Check symbol names in this account.")
                        return
                    req = ProtoOASubscribeSpotsReq(); req.ctidTraderAccountId = self.account_id
                    req.symbolId.extend(found.values()); req.subscribeToSpotTimestamp = True
                    send_request(c, req, "watchlist spot subscription")
                    self._subscribed_symbol_ids.update(found.values())
                    full_req = ProtoOASymbolByIdReq(); full_req.ctidTraderAccountId = self.account_id
                    full_req.symbolId.extend(found.values())
                    send_request(c, full_req, "full watchlist symbol metadata")
                    msg_text = "Spot subscription queued for " + ", ".join(found.keys()) + "; loading trade contract specifications"
                    if missing: msg_text += "; unavailable: " + ", ".join(missing)
                    self.status(msg_text)

                elif isinstance(msg, ProtoOASymbolByIdRes):
                    for symbol in msg.symbol:
                        sid = int(symbol.symbolId)
                        name = self._normalise_symbol(getattr(symbol, "symbolName", self.symbols_by_id.get(sid, str(sid))))
                        self.symbols_by_id[sid] = name
                        self.symbol_metadata[sid] = {
                            "symbol_id": sid, "symbol": name,
                            "digits": int(getattr(symbol, "digits", 5)),
                            "pip_position": int(getattr(symbol, "pipPosition", 4)),
                            "base_asset_id": int(getattr(symbol, "baseAssetId", 0)),
                            "quote_asset_id": int(getattr(symbol, "quoteAssetId", 0)),
                            "min_volume": int(getattr(symbol, "minVolume", 0)),
                            "step_volume": int(getattr(symbol, "stepVolume", 0)),
                            "max_volume": int(getattr(symbol, "maxVolume", 0)),
                            "lot_size": int(getattr(symbol, "lotSize", 0)),
                            "distance_set_in": int(getattr(symbol, "distanceSetIn", -1)),
                            "sl_distance": int(getattr(symbol, "slDistance", -1)),
                            "tp_distance": int(getattr(symbol, "tpDistance", -1)),
                            "guaranteed_stop_loss": bool(getattr(symbol, "guaranteedStopLoss", False)),
                            "trading_mode": int(getattr(symbol, "tradingMode", 0)),
                            "short_selling_enabled": bool(getattr(symbol, "enableShortSelling", True)),
                        }
                        if name in self.symbols:
                            self.symbol_digits[name] = int(getattr(symbol, "digits", 5))
                    self._request_conversion_chains(c)
                    self._subscribe_conversion_spots(c)

                elif isinstance(msg, ProtoOASymbolsForConversionRes):
                    new_ids = []
                    for symbol in msg.symbol:
                        sid = int(symbol.symbolId)
                        self.symbols_by_id[sid] = self._normalise_symbol(symbol.symbolName)
                        if sid not in self.symbol_metadata:
                            new_ids.append(sid)
                    if new_ids:
                        full_req = ProtoOASymbolByIdReq(); full_req.ctidTraderAccountId = self.account_id
                        full_req.symbolId.extend(sorted(set(new_ids)))
                        send_request(c, full_req, "conversion symbol metadata")

                elif isinstance(msg, ProtoOAReconcileRes):
                    self.positions = list(msg.position)
                    self.pending_orders = list(msg.order)
                    self.last_reconcile_monotonic = time.monotonic()
                    self.status(f"DEMO RECONCILED — {len(self.positions)} open positions, {len(self.pending_orders)} pending orders.")

                elif isinstance(msg, ProtoOAExecutionEvent):
                    # Execution events are also surfaced through the general message
                    # callback. The request Deferred receives its correlated response;
                    # reconciliation remains the source of truth for actual positions.
                    if getattr(msg, "errorCode", ""):
                        self.last_order_error = str(msg.errorCode)
                        self.status(f"DEMO ORDER EXECUTION ERROR: {msg.errorCode}")

                elif isinstance(msg, ProtoOAOrderErrorEvent):
                    self.last_order_error = str(getattr(msg, "errorCode", "Order rejected"))
                    desc = str(getattr(msg, "description", ""))
                    self.status(f"DEMO ORDER REJECTED: {self.last_order_error} {desc}".strip())

                elif isinstance(msg, ProtoOASpotEvent):
                    symbol_id = int(msg.symbolId)
                    name = self.symbols_by_id.get(symbol_id)
                    if not name:
                        return
                    # cTrader Open API spot values are represented in 1/100000 price units.
                    previous = self.latest_quotes_by_id.get(symbol_id, {"symbol": name, "bid": None, "ask": None, "timestamp": None})
                    quote = dict(previous)
                    # Only the first snapshot for a symbol is a snapshot; every subsequent
                    # event can be a live update. Conversion symbols are retained too.
                    initial_snapshot = symbol_id not in self._seen_spot_symbols
                    self._seen_spot_symbols.add(symbol_id)
                    if msg.HasField("bid"):
                        quote["bid"] = int(msg.bid) / 100000.0
                    if msg.HasField("ask"):
                        quote["ask"] = int(msg.ask) / 100000.0
                    if msg.HasField("timestamp"):
                        quote["timestamp"] = int(msg.timestamp)
                    quote["symbol"] = name
                    quote["event_kind"] = "initial_snapshot" if initial_snapshot else "market_update"
                    quote["received_monotonic"] = time.monotonic()
                    self.latest_quotes_by_id[symbol_id] = dict(quote)
                    if name in self.WATCHLIST:
                        self.latest[name] = dict(quote)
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


    def _request_conversion_chains(self, connection):
        """Request broker-approved conversion symbol paths for each watched quote asset."""
        if not self.account_id or not self.deposit_asset_id:
            return
        message_type = self._message_types.get("ProtoOASymbolsForConversionReq")
        if message_type is None:
            return
        quote_assets = {int(meta.get("quote_asset_id", 0)) for meta in self.symbol_metadata.values()
                       if meta.get("symbol") in self.WATCHLIST and int(meta.get("quote_asset_id", 0)) > 0}
        for asset_id in quote_assets:
            if asset_id == self.deposit_asset_id or asset_id in self._requested_conversion_assets:
                continue
            req = message_type(); req.ctidTraderAccountId = self.account_id
            req.firstAssetId = asset_id; req.lastAssetId = self.deposit_asset_id
            self._requested_conversion_assets.add(asset_id)
            try:
                d = connection.send(req, responseTimeoutInSeconds=25)
                d.addErrback(lambda failure: self.status("Conversion-chain request failed: " + str(failure)) or None)
            except Exception as exc:
                self.status("Conversion-chain request failed: " + str(exc))

    def _subscribe_conversion_spots(self, connection):
        ids = [sid for sid in self.symbol_metadata if sid not in self._subscribed_symbol_ids]
        if not ids or not self.account_id:
            return
        req = None
        try:
            from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOASubscribeSpotsReq
            req = ProtoOASubscribeSpotsReq(); req.ctidTraderAccountId = self.account_id
            req.symbolId.extend(ids); req.subscribeToSpotTimestamp = True
            d = connection.send(req, responseTimeoutInSeconds=25)
            d.addErrback(lambda failure: self.status("Conversion spot subscription failed: " + str(failure)) or None)
            self._subscribed_symbol_ids.update(ids)
        except Exception as exc:
            self.status("Conversion spot subscription failed: " + str(exc))

    def trading_context(self) -> dict:
        """Return a detached snapshot for risk sizing and execution preflight."""
        return {
            "connected": bool(self.account_id and self._client and getattr(self._client, "isConnected", False)),
            "is_live": False if self.is_demo else None,
            "trading_permission": bool(self.trading_permission),
            "is_limited_risk": bool(self.is_limited_risk),
            "access_rights": self.access_rights,
            "account_id": self.account_id,
            "balance": self.account_balance,
            "money_digits": self.money_digits,
            "deposit_asset_id": self.deposit_asset_id,
            "deposit_currency": self.asset_names.get(int(self.deposit_asset_id or 0), "Unknown"),
            "asset_names": dict(self.asset_names),
            "symbols": dict(self.symbols),
            "symbols_by_id": dict(self.symbols_by_id),
            "symbol_metadata": {k: dict(v) for k, v in self.symbol_metadata.items()},
            "quotes_by_id": {k: dict(v) for k, v in self.latest_quotes_by_id.items()},
            "positions": list(self.positions),
            "pending_orders": list(self.pending_orders),
        }

    def _async_api_request(self, request_name: str, expected_name: str, fields: dict, timeout: int = 25) -> Future:
        future = Future()
        if not self._reactor or not self._client or not self.account_id:
            future.set_exception(RuntimeError("cTrader demo session is not ready.")); return future
        if not self.is_demo:
            future.set_exception(PermissionError("Only DEMO account requests are permitted.")); return future
        write_requests = {"ProtoOANewOrderReq", "ProtoOAAmendPositionSLTPReq", "ProtoOAClosePositionReq"}
        if request_name in write_requests and not self.trading_permission:
            future.set_exception(PermissionError("The cTrader token does not have trading permission. Re-authorise with scope=trading.")); return future
        if request_name in write_requests and self.is_limited_risk:
            future.set_exception(PermissionError("Limited-risk accounts are not enabled in this demo-execution build; no order was sent.")); return future
        # cTrader accessRights: FULL_ACCESS=0, CLOSE_ONLY=1, NO_TRADING=2.
        # Opening/amending is permitted only under FULL_ACCESS. Emergency and
        # daily-loss closes remain permitted under CLOSE_ONLY.
        if request_name in {"ProtoOANewOrderReq", "ProtoOAAmendPositionSLTPReq"} and self.access_rights != 0:
            future.set_exception(PermissionError("The cTrader account is not FULL_ACCESS; opening/amending is blocked.")); return future
        if request_name == "ProtoOAClosePositionReq" and self.access_rights not in (0, 1):
            future.set_exception(PermissionError("The cTrader account does not permit closing positions; inspect the broker account immediately.")); return future

        def _send():
            try:
                request_type = self._message_types[request_name]
                request = request_type()
                for key, value in fields.items():
                    setattr(request, key, value)
                deferred = self._client.send(request, responseTimeoutInSeconds=timeout)
                def _success(raw):
                    try:
                        decoded = self._protobuf_extract(raw)
                        expected = self._expected_types[expected_name]
                        if not isinstance(decoded, expected):
                            if hasattr(decoded, "errorCode"):
                                raise RuntimeError(f"cTrader {decoded.errorCode}: {getattr(decoded, 'description', '')}")
                            raise RuntimeError(f"Unexpected cTrader response {type(decoded).__name__}; expected {expected_name}.")
                        if not future.done(): future.set_result(decoded)
                    except Exception as exc:
                        if not future.done(): future.set_exception(exc)
                    return raw
                def _failure(failure):
                    try: detail = failure.getErrorMessage()
                    except Exception: detail = str(failure)
                    if not future.done(): future.set_exception(RuntimeError(detail))
                    return None
                deferred.addCallbacks(_success, _failure)
            except Exception as exc:
                if not future.done(): future.set_exception(exc)
        try: self._reactor.callFromThread(_send)
        except Exception as exc:
            if not future.done(): future.set_exception(exc)
        return future

    def reconcile_positions(self) -> Future:
        req = self._message_types.get("ProtoOAReconcileReq")
        if req is None:
            f = Future(); f.set_exception(RuntimeError("cTrader reconciliation is unavailable.")); return f
        return self._async_api_request("ProtoOAReconcileReq", "ProtoOAReconcileRes",
                                       {"ctidTraderAccountId": int(self.account_id), "returnProtectionOrders": True})

    def submit_market_order(self, symbol: str, side: str, volume_cents: int, label: str) -> Future:
        if not self.trading_permission:
            f = Future(); f.set_exception(PermissionError("Trading permission not granted.")); return f
        if not self.is_demo:
            f = Future(); f.set_exception(PermissionError("Live account trading is locked in this build.")); return f
        sid = self.symbols.get(str(symbol).upper())
        if not sid:
            f = Future(); f.set_exception(ValueError(f"Symbol {symbol} is not available.")); return f
        order_type = self._message_types.get("ProtoOAOrderType")
        trade_side = self._message_types.get("ProtoOATradeSide")
        if order_type is None or trade_side is None:
            f = Future(); f.set_exception(RuntimeError("cTrader order enums are not loaded.")); return f
        try:
            order_value = order_type.Value("MARKET")
            side_value = trade_side.Value(str(side).upper())
        except Exception as exc:
            f = Future(); f.set_exception(RuntimeError(f"Could not encode cTrader order type/side: {exc}")); return f
        if str(side).upper() == "SELL":
            meta = next((m for m in self.symbol_metadata.values() if m.get("symbol") == str(symbol).upper()), {})
            if not meta.get("short_selling_enabled", False):
                f = Future(); f.set_exception(PermissionError(f"Short selling is disabled for {symbol} on this demo account.")); return f
        self.last_order_error = None
        return self._async_api_request("ProtoOANewOrderReq", "ProtoOAExecutionEvent", {
            "ctidTraderAccountId": int(self.account_id), "symbolId": int(sid),
            "orderType": order_value, "tradeSide": side_value,
            "timeInForce": self._message_types["ProtoOATimeInForce"].Value("IMMEDIATE_OR_CANCEL"),
            "volume": int(volume_cents), "label": str(label)[:100],
            "comment": "MT5 Auto Trader DEMO", "clientOrderId": str(label)[:50],
        }, timeout=35)

    def amend_position_protection(self, position_id: int, stop_loss: float, take_profit: float) -> Future:
        return self._async_api_request("ProtoOAAmendPositionSLTPReq", "ProtoOAExecutionEvent", {
            "ctidTraderAccountId": int(self.account_id), "positionId": int(position_id),
            "stopLoss": float(stop_loss), "takeProfit": float(take_profit),
        }, timeout=30)

    def close_demo_position(self, position_id: int, volume_cents: int) -> Future:
        return self._async_api_request("ProtoOAClosePositionReq", "ProtoOAExecutionEvent", {
            "ctidTraderAccountId": int(self.account_id), "positionId": int(position_id),
            "volume": int(volume_cents),
        }, timeout=30)

    def get_expected_margin(self, symbol: str, volume_cents: int) -> Future:
        """Ask cTrader for the account-currency margin estimate before an order."""
        future = Future()
        sid = self.symbols.get(str(symbol).upper())
        if not sid:
            future.set_exception(ValueError(f"Symbol {symbol} is unavailable.")); return future
        if not self._reactor or not self._client or not self.account_id:
            future.set_exception(RuntimeError("cTrader demo session is not ready.")); return future
        def _send():
            try:
                req = self._message_types["ProtoOAExpectedMarginReq"]()
                req.ctidTraderAccountId = int(self.account_id)
                req.symbolId = int(sid)
                req.volume.append(int(volume_cents))
                d = self._client.send(req, responseTimeoutInSeconds=20)
                def _ok(raw):
                    try:
                        msg = self._protobuf_extract(raw)
                        if not isinstance(msg, self._expected_types["ProtoOAExpectedMarginRes"]):
                            raise RuntimeError(f"Unexpected expected-margin response: {type(msg).__name__}")
                        if not future.done(): future.set_result(msg)
                    except Exception as exc:
                        if not future.done(): future.set_exception(exc)
                    return raw
                def _err(failure):
                    if not future.done(): future.set_exception(RuntimeError(failure.getErrorMessage()))
                    return None
                d.addCallbacks(_ok, _err)
            except Exception as exc:
                if not future.done(): future.set_exception(exc)
        self._reactor.callFromThread(_send)
        return future

    def get_unrealized_pnl(self) -> Future:
        return self._async_api_request("ProtoOAGetPositionUnrealizedPnLReq", "ProtoOAGetPositionUnrealizedPnLRes",
                                       {"ctidTraderAccountId": int(self.account_id)}, timeout=20)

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
