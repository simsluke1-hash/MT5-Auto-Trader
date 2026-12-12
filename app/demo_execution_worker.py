"""Single-candle, DEMO-only execution worker.

The worker is deliberately fail-closed: one market order can be submitted only
for a newly closed cTrader M5 candle, with fresh broker quotes, 1,000+ local
M5 candles, a valid local Ollama assessment, a valid broker contract and margin
estimate. MARKET orders are followed immediately by a separate broker-side
SL/TP amendment and reconciliation. A failed protection amendment triggers an
emergency close attempt; ambiguous order submissions are never retried.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import math
import threading
import time
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QThread, Signal

from ai import ollama_client
from ai.risk_advisor import build_market_features, assess_with_ollama
from data.store import Store
from engine.demo_execution import (
    build_order_plan,
    adverse_fill_slippage,
    quote_to_deposit_rate,
    require_demo_trading_ready,
    require_demo_monitor_ready,
)
from engine.dynamic_risk import DynamicRiskController
from engine.strategy import add_indicators, generate_signal


BOT_LABEL_PREFIX = "MT5AT_DEMO_"


def _wait(future, timeout: float, label: str):
    try:
        return future.result(timeout=timeout)
    except Exception as exc:
        raise RuntimeError(f"{label} failed: {exc}") from exc


def _position_label(position) -> str:
    try:
        return str(position.tradeData.label)
    except Exception:
        return ""


def _position_id(position) -> int:
    return int(getattr(position, "positionId", 0))


def _position_volume(position) -> int:
    try:
        return int(position.tradeData.volume)
    except Exception:
        return 0


def _has_field(message, name: str) -> bool:
    try:
        return bool(message.HasField(name))
    except Exception:
        return getattr(message, name, None) is not None


def _verify_position_protection(session, position_id: int, expected_sl: float, expected_tp: float,
                                digits: int, attempts: int = 6):
    """Reconcile until cTrader reports both server-side protections."""
    tolerance = max(0.5 * (10 ** (-digits)), 1e-8)
    last_position = None
    for _ in range(attempts):
        response = _wait(session.reconcile_positions(), 30, "Position reconciliation")
        positions = list(response.position)
        last_position = next((p for p in positions if _position_id(p) == int(position_id)), None)
        if last_position is not None:
            sl = float(getattr(last_position, "stopLoss", 0) or 0)
            tp = float(getattr(last_position, "takeProfit", 0) or 0)
            if sl > 0 and tp > 0 and abs(sl - expected_sl) <= tolerance and abs(tp - expected_tp) <= tolerance:
                return last_position
        time.sleep(1.0)
    raise RuntimeError("cTrader did not confirm both the stop-loss and take-profit on the open position.")


def _emergency_close(session, position, log_callback):
    position_id = _position_id(position)
    volume = _position_volume(position)
    if not position_id or volume <= 0:
        raise RuntimeError("Emergency close cannot be constructed: broker position ID or volume is missing.")
    log_callback("CRITICAL", f"Protection was not confirmed. Attempting emergency close of demo position {position_id}.")
    _wait(session.close_demo_position(position_id, volume), 35, "Emergency position close")
    for _ in range(8):
        response = _wait(session.reconcile_positions(), 30, "Emergency-close reconciliation")
        remains = next((p for p in response.position if _position_id(p) == position_id), None)
        if remains is None:
            log_callback("CRITICAL", f"Emergency close verified for demo position {position_id}.")
            return
        time.sleep(1.0)
    raise RuntimeError(f"CRITICAL: emergency close was requested but position {position_id} is still open. Stop the bot and inspect cTrader immediately.")


class DemoPreflightWorker(QThread):
    """Read-only DEMO execution preflight. It never submits orders."""
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, session, store_path: str, model: str, risk_ceiling_pct: float,
                 daily_loss_pct: float, max_trades_per_day: int, parent=None):
        super().__init__(parent)
        self.session = session
        self.store_path = str(store_path)
        self.model = str(model)
        self.risk_ceiling_pct = float(risk_ceiling_pct)
        self.daily_loss_pct = float(daily_loss_pct)
        self.max_trades_per_day = int(max_trades_per_day)

    def run(self):
        try:
            self.completed.emit(self._check())
        except Exception as exc:
            self.failed.emit(str(exc))

    def _check(self):
        store = Store(self.store_path)
        context = self.session.trading_context()
        require_demo_trading_ready(context)
        if context.get("is_limited_risk"):
            raise RuntimeError("Limited-risk DEMO accounts are not supported by this execution build.")
        if context.get("access_rights") != 0:
            raise RuntimeError("The cTrader account does not have FULL_ACCESS trading rights. Check account permissions with the broker.")
        balance = float(context.get("balance") or 0)
        if balance <= 0:
            raise RuntimeError("cTrader did not provide a valid DEMO account balance.")
        if not 0.05 <= self.risk_ceiling_pct <= 0.25:
            raise RuntimeError("The demo risk ceiling must be between 0.05% and 0.25%.")
        if not 0.1 <= self.daily_loss_pct <= 1.0:
            raise RuntimeError("The demo daily equity loss stop must be between 0.1% and 1.0%.")
        if not 1 <= self.max_trades_per_day <= 8:
            raise RuntimeError("The demo trade limit must be between 1 and 8 trades per UTC day.")

        ollama_state = ollama_client.start_server_if_needed()
        installed = set(ollama_state.get("models", []))
        if self.model not in installed:
            raise RuntimeError(f"Selected Ollama model '{self.model}' is not installed locally.")
        ollama_client.test_model(self.model)

        coverage = {}
        for symbol in ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY"):
            if symbol not in context.get("symbols", {}):
                raise RuntimeError(f"The cTrader DEMO account does not expose {symbol}.")
            sid = int(context["symbols"][symbol])
            meta = context["symbol_metadata"].get(sid)
            if not meta:
                raise RuntimeError(f"Broker contract metadata is missing for {symbol}.")
            if int(meta.get("trading_mode", -1)) != 0:
                raise RuntimeError(f"{symbol} is not currently enabled for trading by the broker.")
            required = ("digits", "pip_position", "base_asset_id", "quote_asset_id",
                        "min_volume", "step_volume", "max_volume", "lot_size",
                        "distance_set_in", "sl_distance", "tp_distance")
            missing = [key for key in required if key not in meta or int(meta.get(key, -1)) < 0]
            if missing:
                raise RuntimeError(f"Broker contract metadata is incomplete for {symbol}: {', '.join(missing)}.")
            if int(meta["lot_size"]) <= 0 or int(meta["min_volume"]) <= 0 or int(meta["step_volume"]) <= 0:
                raise RuntimeError(f"Broker lot size or minimum volume is invalid for {symbol}.")
            if int(meta["distance_set_in"]) != 1:
                raise RuntimeError(f"{symbol} uses a stop-distance mode not supported by this first execution release.")
            candles = store.load_merged_candles(symbol, "M5", limit=5000)
            if len(candles) < 1000:
                raise RuntimeError(f"{symbol}: only {len(candles):,} M5 candles stored; at least 1,000 are required.")
            build_market_features(candles)
            coverage[symbol] = len(candles)

        reconciliation = _wait(self.session.reconcile_positions(), 30, "DEMO preflight reconciliation")
        positions = list(reconciliation.position)
        pending = list(reconciliation.order)
        self.session.positions = positions
        self.session.pending_orders = pending
        if positions:
            raise RuntimeError(f"Preflight blocked: the DEMO account already has {len(positions)} open position(s). Close or manage them before starting this single-position bot.")
        if pending:
            raise RuntimeError(f"Preflight blocked: the DEMO account has {len(pending)} pending order(s). Cancel or resolve them before starting.")

        now = datetime.now(timezone.utc)
        day_key = now.strftime("%Y-%m-%d")
        day_state = store.get_demo_day_state(str(context["account_id"]), day_key, balance)
        if day_state["locked"]:
            raise RuntimeError("Today's demo account is locked: " + day_state["lock_reason"])
        if day_state["trades_count"] >= self.max_trades_per_day:
            raise RuntimeError("Today's maximum demo trade count has already been reached.")

        return {
            "status": "READY", "account_id": str(context["account_id"]),
            "balance": balance, "currency": context.get("deposit_currency", "account currency"),
            "risk_ceiling_pct": self.risk_ceiling_pct,
            "daily_loss_pct": self.daily_loss_pct,
            "max_trades_per_day": self.max_trades_per_day,
            "history": coverage, "model": self.model,
            "market_note": "No live quote is required to arm the bot. It will wait for a fresh completed cTrader M5 candle; cached/weekend snapshots cannot trigger an order."
        }


class DemoExecutionWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)
    log = Signal(str, str)

    def __init__(self, session, store_path: str, symbol: str, candle_time_ms: int,
                 model: str, risk_ceiling_pct: float, daily_loss_pct: float,
                 max_trades_per_day: int, stop_event: threading.Event, parent=None):
        super().__init__(parent)
        self.session = session
        self.store_path = str(store_path)
        self.symbol = str(symbol).upper()
        self.candle_time_ms = int(candle_time_ms)
        self.model = str(model)
        self.risk_ceiling_pct = float(risk_ceiling_pct)
        self.daily_loss_pct = min(1.0, max(0.1, float(daily_loss_pct)))
        self.max_trades_per_day = min(8, max(1, int(max_trades_per_day)))
        self.stop_event = stop_event

    def _log(self, level, message):
        self.log.emit(str(level), str(message))

    def run(self):
        try:
            result = self._process()
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _process(self):
        store = Store(self.store_path)
        if self.stop_event.is_set():
            return {"status": "STOPPED", "symbol": self.symbol, "message": "Bot stop requested; no order was submitted."}

        context = self.session.trading_context()
        require_demo_trading_ready(context)
        if context.get("is_limited_risk"):
            raise PermissionError("This release refuses limited-risk accounts because their guaranteed-stop requirements need a separate implementation.")
        if not self.model:
            raise RuntimeError("No local Ollama model is selected.")
        if self.symbol not in context.get("symbols", {}):
            raise RuntimeError(f"{self.symbol} is not available on the selected cTrader demo account.")
        symbol_id = int(context["symbols"][self.symbol])
        symbol_meta = context["symbol_metadata"].get(symbol_id)
        if not symbol_meta:
            raise RuntimeError(f"Broker contract metadata for {self.symbol} is not loaded.")
        if int(symbol_meta.get("trading_mode", -1)) != 0:
            raise RuntimeError(f"{self.symbol} is not currently enabled for trading by the broker (tradingMode={symbol_meta.get('trading_mode')}).")
        if int(symbol_meta.get("lot_size", 0)) <= 0:
            raise RuntimeError(f"Broker lot-size metadata for {self.symbol} is missing; order sizing cannot be trusted.")

        # Require the exact newly completed live M5 bar that triggered this worker.
        candles = store.load_merged_candles(self.symbol, "M5", limit=5000)
        if len(candles) < 1000:
            raise RuntimeError(f"{self.symbol} has only {len(candles):,} M5 candles; 1,000 validated candles are required before demo execution.")
        latest = candles[-1]
        if int(latest["time_ms"]) != self.candle_time_ms or latest.get("source") != "cTrader live mid":
            raise RuntimeError("The latest stored bar is not the exact newly completed cTrader M5 candle; no trade considered.")
        now_ms = int(time.time() * 1000)
        candle_age_ms = now_ms - (self.candle_time_ms + 5 * 60_000)
        if candle_age_ms < -5_000 or candle_age_ms > 120_000:
            raise RuntimeError("The completed M5 candle is too old or has an invalid timestamp; entry blocked.")

        # Deterministic strategy direction; Ollama may only reduce risk.
        frame = pd.DataFrame(candles)
        frame["time"] = pd.to_datetime(frame["time_ms"], unit="ms", utc=True)
        indicator_frame = add_indicators(frame)
        signal = generate_signal(indicator_frame.iloc[-1])
        if signal not in {"BUY", "SELL"}:
            return {"status": "NO_SIGNAL", "symbol": self.symbol, "message": "Strategy returned FLAT; no order was submitted."}
        if signal == "SELL" and not symbol_meta.get("short_selling_enabled", False):
            raise PermissionError(f"Short selling is disabled for {self.symbol}; SELL signal blocked.")

        if self.stop_event.is_set():
            return {"status": "STOPPED", "symbol": self.symbol, "message": "Bot stop requested before AI review; no order was submitted."}

        # Local AI risk assessment, freshly generated for this candidate.
        ollama_client.start_server_if_needed()
        features = build_market_features(candles)
        assessment = assess_with_ollama(self.model, features)
        if assessment.get("data_quality") != "adequate":
            raise RuntimeError("AI dataset quality is not adequate; this candidate is blocked.")

        controller = DynamicRiskController(ceiling_pct=min(self.risk_ceiling_pct, 0.25))
        previous = store.latest_ai_assessment(self.symbol)
        if previous:
            try:
                old_dt = datetime.fromisoformat(str(previous[0]).replace("Z", "+00:00"))
                if old_dt.tzinfo is None:
                    old_dt = old_dt.replace(tzinfo=timezone.utc)
                controller.multiplier = float(previous[4])
                controller.updated_at_ms = int(old_dt.timestamp() * 1000)
                controller.timeframe = str(previous[3] or "M5")
            except Exception:
                controller.invalidate("Previous AI assessment could not be restored safely.")
        applied_risk = controller.apply_assessment(assessment, "M5", int(time.time() * 1000))
        store.save_ai_assessment(self.model, self.symbol, "M5", assessment, features)
        ai_multiplier = float(controller.multiplier or 0.0)
        if ai_multiplier <= 0 or applied_risk <= 0:
            raise RuntimeError("Ollama recommended zero risk; trade blocked.")

        if self.stop_event.is_set():
            return {"status": "STOPPED", "symbol": self.symbol, "message": "Bot stop requested after AI assessment; no order was submitted."}

        # Re-read the API context after potentially slow local inference. Quotes must be live now.
        context = self.session.trading_context()
        require_demo_trading_ready(context)
        symbol_id = int(context["symbols"][self.symbol])
        symbol_meta = context["symbol_metadata"].get(symbol_id)
        quote = context["quotes_by_id"].get(symbol_id)
        if not quote or quote.get("event_kind") != "market_update":
            raise RuntimeError("No subsequent cTrader market-update quote is available; initial snapshots cannot trigger trades.")
        if time.monotonic() - float(quote.get("received_monotonic", 0)) > 30:
            raise RuntimeError("The cTrader quote is older than 30 seconds; entry blocked.")
        quote_stamp = int(quote.get("timestamp", 0) or 0)
        if quote_stamp <= 0 or abs(int(time.time() * 1000) - quote_stamp) > 30_000:
            raise RuntimeError("The cTrader source timestamp is stale or unverified; entry blocked.")
        bid = float(quote.get("bid") or 0)
        ask = float(quote.get("ask") or 0)
        if bid <= 0 or ask < bid:
            raise RuntimeError("Invalid broker bid/ask quote; entry blocked.")

        # Reconcile broker state immediately before considering a new order.
        reconcile = _wait(self.session.reconcile_positions(), 30, "Pre-trade position reconciliation")
        positions = list(reconcile.position)
        pending = list(reconcile.order)
        self.session.positions = positions
        self.session.pending_orders = pending

        now = datetime.now(timezone.utc)
        day_key = now.strftime("%Y-%m-%d")
        balance = float(context.get("balance") or 0)
        if balance <= 0:
            raise RuntimeError("cTrader demo account balance is unavailable.")
        day_state = store.get_demo_day_state(str(context["account_id"]), day_key, balance)
        if day_state["locked"]:
            raise RuntimeError("Today's demo account has been locked by the daily-loss protection: " + day_state["lock_reason"])
        if day_state["trades_count"] >= self.max_trades_per_day:
            store.lock_demo_day(str(context["account_id"]), day_key, "Maximum demo trades per UTC day reached.")
            raise RuntimeError("Maximum of eight demo trades for today reached; daily entry lock applied.")
        daily_loss_now = max(0.0, (day_state["start_balance"] - balance) / day_state["start_balance"] * 100.0)
        if daily_loss_now >= self.daily_loss_pct:
            store.lock_demo_day(str(context["account_id"]), day_key, f"Daily loss stop reached: {daily_loss_now:.2f}%.")
            raise RuntimeError(f"Daily loss stop reached ({daily_loss_now:.2f}%); new entries locked.")
        if pending:
            raise RuntimeError("The demo account has pending orders. No additional orders will be submitted.")
        if positions:
            # The app supports one position at a time. Existing positions are never pyramided.
            return {"status": "POSITION_OPEN", "symbol": self.symbol,
                    "message": f"There are already {len(positions)} open account position(s). No additional order was submitted."}

        deposit_asset_id = int(context.get("deposit_asset_id") or 0)
        quote_asset_id = int(symbol_meta.get("quote_asset_id") or 0)
        conversion = quote_to_deposit_rate(quote_asset_id, deposit_asset_id,
                                           context["symbol_metadata"], context["quotes_by_id"],
                                           max_age_seconds=30.0)
        final_row = indicator_frame.iloc[-1]
        atr = float(final_row["atr"])
        ceiling = min(0.25, float(self.risk_ceiling_pct))
        plan = build_order_plan(
            symbol=self.symbol, side=signal, bid=bid, ask=ask, atr=atr,
            balance=balance, user_risk_ceiling_pct=ceiling,
            ai_multiplier=ai_multiplier, quote_to_deposit=conversion,
            symbol_meta=symbol_meta, stop_atr=1.5, reward_risk=2.0,
            max_risk_pct_hard_cap=0.25, execution_cost_buffer=1.15,
        )
        # This first execution release supports only explicit points-mode stop
        # distances. Percentage-mode stops are rejected until separately tested.
        distance_mode = int(symbol_meta.get("distance_set_in", -1))
        if distance_mode != 1:
            raise RuntimeError("This demo build only supports broker stop distances expressed in points; trade blocked.")
        if int(symbol_meta.get("sl_distance", -1)) < 0 or int(symbol_meta.get("tp_distance", -1)) < 0:
            raise RuntimeError("Broker minimum stop/target distance metadata is missing; trade blocked.")
        min_sl = float(symbol_meta["sl_distance"]) / (10 ** int(symbol_meta["digits"]))
        min_tp = float(symbol_meta["tp_distance"]) / (10 ** int(symbol_meta["digits"]))
        if plan.stop_distance + 1e-12 < min_sl or plan.stop_distance * 2.0 + 1e-12 < min_tp:
            raise RuntimeError("ATR stop/target is inside the broker's minimum protection distance; trade blocked.")

        # Broker-side margin estimate; if it cannot be obtained, fail closed.
        margin_response = _wait(self.session.get_expected_margin(self.symbol, plan.volume_cents), 25, "Broker expected-margin check")
        margins = list(getattr(margin_response, "margin", []))
        if not margins:
            raise RuntimeError("cTrader returned no margin estimate; trade blocked.")
        margin_row = margins[0]
        margin_field = "buyMargin" if signal == "BUY" else "sellMargin"
        margin_digits = int(getattr(margin_response, "moneyDigits", context.get("money_digits", 2)))
        required_margin = float(getattr(margin_row, margin_field, 0)) / (10 ** margin_digits)
        if not math.isfinite(required_margin) or required_margin <= 0:
            raise RuntimeError("cTrader expected-margin response is invalid; trade blocked.")
        if required_margin > balance * 0.25:
            raise RuntimeError(f"Required margin ({required_margin:.2f}) exceeds the 25% demo margin-use guard.")

        if self.stop_event.is_set():
            return {"status": "STOPPED", "symbol": self.symbol, "message": "Bot stop requested before order submission; no order was sent."}

        # A persistent, unique label prevents duplicate order retries after timeouts/restarts.
        label_seed = f"{context['account_id']}|{self.symbol}|{self.candle_time_ms}"
        label = BOT_LABEL_PREFIX + hashlib.sha256(label_seed.encode()).hexdigest()[:24]
        if not store.create_demo_intent(context["account_id"], self.symbol, self.candle_time_ms, label):
            raise RuntimeError("An execution intent already exists for this symbol/candle. Duplicate submission is blocked.")
        store.update_demo_intent(label, "SUBMITTING", f"{signal} {plan.volume_cents} cents; risk={applied_risk:.4f}%")
        self._log("WARNING", f"DEMO ORDER: {signal} {self.symbol}; estimated risk {plan.estimated_loss:.2f} {context['asset_names'].get(deposit_asset_id, 'account currency')}; broker margin {required_margin:.2f}. Submitting once.")

        # Count a submitted entry attempt before sending it. If the app or network
        # fails after the broker receives the request, the daily cap still survives.
        trades_today = store.increment_demo_trade_count(str(context["account_id"]), day_key)
        execution_event = None
        submit_error = None
        try:
            execution_event = _wait(self.session.submit_market_order(self.symbol, signal, plan.volume_cents, label),
                                    40, "cTrader market-order submission")
            if getattr(execution_event, "errorCode", ""):
                raise RuntimeError(f"cTrader rejected order: {execution_event.errorCode}")
        except Exception as exc:
            submit_error = str(exc)
            self._log("WARNING", f"Order response was ambiguous ({submit_error}); reconciling before any further action. The order will NOT be retried automatically.")

        # Whether ACCEPTED or the response timed out, reconcile by our unique label.
        # A reconciliation failure after submission is an UNKNOWN order state: lock
        # the day and stop the bot rather than risk sending a duplicate.
        position = None
        last_reconcile_error = None
        for _ in range(12):
            try:
                response = _wait(self.session.reconcile_positions(), 30, "Post-submit position reconciliation")
            except Exception as exc:
                last_reconcile_error = str(exc)
                time.sleep(1.0)
                continue
            positions = list(response.position)
            self.session.positions = positions
            position = next((p for p in positions if _position_label(p) == label), None)
            if position is not None:
                break
            pending_orders = list(response.order)
            if any(str(getattr(getattr(o, "tradeData", None), "label", "")) == label for o in pending_orders):
                time.sleep(1.0)
                continue
            time.sleep(1.0)
        if position is None:
            detail = submit_error or last_reconcile_error or "Order response received but no matching filled position was confirmed."
            store.update_demo_intent(label, "UNKNOWN", detail)
            store.lock_demo_day(str(context["account_id"]), day_key, "Order outcome could not be confirmed after submission. Manual cTrader inspection is required; no retry permitted.")
            self.stop_event.set()
            raise RuntimeError("CRITICAL: order submission outcome is UNKNOWN. The demo day is locked and the bot has fail-stopped. Inspect cTrader orders and positions manually before restarting.")

        position_id = _position_id(position)
        digits = int(symbol_meta["digits"])
        # Use the broker-reported VWAP only. Never substitute the pre-submit
        # quote for a missing execution price when calculating server-side stops.
        actual_entry = float(getattr(position, "price", 0) or 0)
        actual_volume_cents = _position_volume(position)
        if not position_id or actual_volume_cents <= 0 or actual_volume_cents > plan.volume_cents:
            store.update_demo_intent(label, "POSITION_MISMATCH", "Broker-reconciled position ID/volume did not match the permitted request.")
            store.lock_demo_day(str(context["account_id"]), day_key, "Unexpected broker fill volume/position ID; the demo day is locked after emergency handling.")
            try:
                _emergency_close(self.session, position, self._log)
            except Exception as close_error:
                self.stop_event.set()
                raise RuntimeError(f"CRITICAL POSITION MISMATCH for demo position {position_id}. Emergency close failed: {close_error}") from close_error
            raise RuntimeError("Broker filled a position with an unexpected volume; it was emergency-closed and the demo day is locked.")
        if actual_entry <= 0 or not math.isfinite(actual_entry):
            store.update_demo_intent(label, "INVALID_FILL_PRICE", "Broker position returned an invalid average fill price.")
            store.lock_demo_day(str(context["account_id"]), day_key, "Invalid broker fill price; demo day locked after emergency handling.")
            try:
                _emergency_close(self.session, position, self._log)
            except Exception as close_error:
                self.stop_event.set()
                raise RuntimeError(f"CRITICAL: invalid fill price and emergency close failed: {close_error}") from close_error
            raise RuntimeError("Broker fill price was invalid; the position was emergency-closed and the demo day is locked.")

        pip_size = 10.0 ** (-int(symbol_meta["pip_position"]))
        adverse_slippage, slippage_limit = adverse_fill_slippage(
            signal, plan.entry, actual_entry, bid, ask, pip_size
        )
        if adverse_slippage > slippage_limit:
            detail = f"Adverse fill slippage {adverse_slippage:.8f} exceeded limit {slippage_limit:.8f}."
            store.update_demo_intent(label, "SLIPPAGE_REJECTED", detail)
            store.lock_demo_day(str(context["account_id"]), day_key, detail + " Demo day locked after emergency handling.")
            try:
                _emergency_close(self.session, position, self._log)
            except Exception as close_error:
                self.stop_event.set()
                raise RuntimeError(f"CRITICAL: {detail} Emergency close failed: {close_error}") from close_error
            raise RuntimeError(detail + " The position was emergency-closed and the demo day is locked.")
        sign = 1.0 if signal == "BUY" else -1.0
        actual_sl = round(actual_entry - sign * plan.stop_distance, digits)
        actual_tp = round(actual_entry + sign * plan.stop_distance * 2.0, digits)
        try:
            # Re-check the post-fill quote and broker minimum distances immediately
            # before setting the server-side SL/TP. If price moved too far, close.
            post_context = self.session.trading_context()
            post_quote = post_context["quotes_by_id"].get(symbol_id)
            if (not post_quote or post_quote.get("event_kind") != "market_update"
                    or time.monotonic() - float(post_quote.get("received_monotonic", 0)) > 30):
                raise RuntimeError("No fresh post-fill broker quote is available to validate protection.")
            post_bid = float(post_quote.get("bid") or 0)
            post_ask = float(post_quote.get("ask") or 0)
            if post_bid <= 0 or post_ask < post_bid:
                raise RuntimeError("Invalid post-fill quote while validating protection.")
            min_sl_distance = float(symbol_meta["sl_distance"]) / (10 ** digits)
            min_tp_distance = float(symbol_meta["tp_distance"]) / (10 ** digits)
            if signal == "BUY":
                if post_bid - actual_sl < min_sl_distance or actual_tp - post_ask < min_tp_distance:
                    raise RuntimeError("Post-fill price movement makes planned SL/TP closer than broker minimum distances.")
            else:
                if actual_sl - post_ask < min_sl_distance or post_bid - actual_tp < min_tp_distance:
                    raise RuntimeError("Post-fill price movement makes planned SL/TP closer than broker minimum distances.")
            _wait(self.session.amend_position_protection(position_id, actual_sl, actual_tp), 35, "Broker stop-loss/take-profit amendment")
            protected = _verify_position_protection(self.session, position_id, actual_sl, actual_tp, digits)
        except Exception as protection_error:
            store.update_demo_intent(label, "PROTECTION_FAILED", str(protection_error))
            store.lock_demo_day(str(context["account_id"]), day_key,
                                "Broker-side protection could not be verified; demo day locked after emergency handling.")
            try:
                _emergency_close(self.session, position, self._log)
            except Exception as close_error:
                self.stop_event.set()
                raise RuntimeError(f"CRITICAL UNPROTECTED DEMO POSITION {position_id}. Protection failed: {protection_error}. Emergency close failed: {close_error}") from close_error
            raise RuntimeError(f"Position {position_id} was closed because broker-side SL/TP could not be verified: {protection_error}. The demo day is locked.")

        plan_dict = {
            "symbol": self.symbol, "side": signal, "volume_cents": int(actual_volume_cents),
            "entry": actual_entry, "stop_loss": actual_sl, "take_profit": actual_tp,
            "risk_budget": float(plan.risk_budget), "estimated_loss": float(plan.estimated_loss),
        }
        store.record_demo_trade(str(context["account_id"]), day_key, plan_dict,
                                position_id=position_id, status="OPEN_PROTECTED",
                                note=f"label={label}; model={self.model}; multiplier={ai_multiplier:.2f}; regime={assessment['market_regime']}")
        store.update_demo_intent(label, "OPEN_PROTECTED", f"position_id={position_id}; SL={actual_sl}; TP={actual_tp}")
        self._log("SUCCESS", f"DEMO POSITION OPEN AND PROTECTED: {signal} {self.symbol} position={position_id}; volume={plan.volume_cents/100:.2f} units; entry={actual_entry}; SL={actual_sl}; TP={actual_tp}; estimated loss={plan.estimated_loss:.2f}; AI multiplier={ai_multiplier:.2f}.")
        return {
            "status": "OPEN_PROTECTED", "symbol": self.symbol, "side": signal,
            "position_id": position_id, "entry": actual_entry, "stop_loss": actual_sl,
            "take_profit": actual_tp, "volume_cents": plan.volume_cents,
            "estimated_loss": plan.estimated_loss, "risk_budget": plan.risk_budget,
            "ai_multiplier": ai_multiplier, "effective_risk_pct": applied_risk,
            "market_regime": assessment["market_regime"], "risk_note": assessment["risk_note"],
            "trades_today": trades_today,
        }


class DemoMonitorWorker(QThread):
    """Monitor daily demo equity stop and close only MT5 Auto Trader-labelled positions."""
    completed = Signal(object)
    failed = Signal(str)
    log = Signal(str, str)

    def __init__(self, session, store_path: str, daily_loss_pct: float, parent=None):
        super().__init__(parent)
        self.session = session
        self.store_path = str(store_path)
        self.daily_loss_pct = min(1.0, max(0.1, float(daily_loss_pct)))

    def run(self):
        try:
            self.completed.emit(self._monitor())
        except Exception as exc:
            self.failed.emit(str(exc))

    def _monitor(self):
        store = Store(self.store_path)
        context = self.session.trading_context()
        require_demo_monitor_ready(context)
        balance = float(context.get("balance") or 0)
        if balance <= 0:
            raise RuntimeError("Demo account balance unavailable during safety monitoring.")
        now = datetime.now(timezone.utc)
        day_key = now.strftime("%Y-%m-%d")
        state = store.get_demo_day_state(context["account_id"], day_key, balance)
        reconciliation = _wait(self.session.reconcile_positions(), 25, "Safety position reconciliation")
        positions = list(reconciliation.position)
        self.session.positions = positions
        open_ids = {_position_id(p) for p in positions}
        store.sync_demo_trade_status(context["account_id"], open_ids)
        unrealized = 0.0
        if positions:
            pnl_response = _wait(self.session.get_unrealized_pnl(), 25, "Demo unrealized P/L query")
            digits = int(getattr(pnl_response, "moneyDigits", context.get("money_digits", 2)))
            unrealized = sum(int(getattr(p, "netUnrealizedPnL", 0)) for p in getattr(pnl_response, "positionUnrealizedPnL", [])) / (10 ** digits)
        equity = balance + unrealized
        loss_pct = max(0.0, (state["start_balance"] - equity) / state["start_balance"] * 100.0)
        if loss_pct < self.daily_loss_pct:
            return {"status": "MONITOR_OK", "equity": equity, "daily_loss_pct": loss_pct,
                    "positions": len(positions),
                    "bot_positions": sum(1 for p in positions if _position_label(p).startswith(BOT_LABEL_PREFIX)),
                    "locked": state["locked"]}
        reason = f"Daily demo equity loss stop reached: {loss_pct:.2f}% (limit {self.daily_loss_pct:.2f}%)."
        store.lock_demo_day(str(context["account_id"]), day_key, reason)
        bot_positions = [p for p in positions if _position_label(p).startswith(BOT_LABEL_PREFIX)]
        for position in bot_positions:
            position_id = _position_id(position)
            volume = _position_volume(position)
            _wait(self.session.close_demo_position(position_id, volume), 35, "Daily-loss emergency close")
        if bot_positions:
            for _ in range(8):
                response = _wait(self.session.reconcile_positions(), 25, "Daily-loss close verification")
                remaining = [_position_id(p) for p in response.position if _position_label(p).startswith(BOT_LABEL_PREFIX)]
                if not remaining:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Daily-loss stop activated, but a bot-owned position remains open after close request. Inspect cTrader immediately.")
        final_reconcile = _wait(self.session.reconcile_positions(), 25, "Post-stop final reconciliation")
        final_ids = {_position_id(p) for p in final_reconcile.position}
        store.sync_demo_trade_status(context["account_id"], final_ids)
        return {"status": "DAILY_LOSS_LOCKED", "equity": equity, "daily_loss_pct": loss_pct,
                "closed_bot_positions": len(bot_positions),
                "bot_positions": sum(1 for p in final_reconcile.position if _position_label(p).startswith(BOT_LABEL_PREFIX)),
                "reason": reason}
