"""Fail-closed sizing and execution guards for cTrader DEMO trading.

All quantities are converted to the cTrader Open API volume unit (0.01 of a
base unit). If contract metadata, a fresh quote, or currency conversion is
missing, the order is rejected rather than guessed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import time
from typing import Mapping


@dataclass(frozen=True)
class OrderPlan:
    symbol: str
    side: str
    volume_cents: int
    entry: float
    stop_loss: float
    take_profit: float
    stop_distance: float
    risk_budget: float
    estimated_loss: float
    quote_to_deposit: float
    spread_pips: float


def quote_to_deposit_rate(
    source_asset_id: int,
    deposit_asset_id: int,
    symbol_metadata: Mapping[int, dict],
    quotes_by_id: Mapping[int, dict],
    *,
    max_age_seconds: float = 30.0,
    now_monotonic: float | None = None,
    now_epoch_ms: int | None = None,
) -> float:
    """Find a conservative live conversion path using cTrader bid/ask quotes.

    base -> quote uses BID; quote -> base uses 1/ASK. Only fresh, timestamped
    quotes are accepted. A missing path is a hard rejection.
    """
    source_asset_id = int(source_asset_id)
    deposit_asset_id = int(deposit_asset_id)
    if source_asset_id == deposit_asset_id:
        return 1.0
    now_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)
    now_ms = int(time.time() * 1000) if now_epoch_ms is None else int(now_epoch_ms)
    graph: dict[int, list[tuple[int, float]]] = {}
    for symbol_id, meta in symbol_metadata.items():
        quote = quotes_by_id.get(int(symbol_id))
        if not quote:
            continue
        try:
            bid = float(quote.get("bid"))
            ask = float(quote.get("ask"))
            received = float(quote.get("received_monotonic", 0))
            stamp = int(quote.get("timestamp", 0))
            base_id = int(meta.get("base_asset_id", 0))
            quote_id = int(meta.get("quote_asset_id", 0))
        except (TypeError, ValueError):
            continue
        if min(bid, ask, received, stamp, base_id, quote_id) <= 0 or ask < bid:
            continue
        if now_mono - received > max_age_seconds or now_ms - stamp > int(max_age_seconds * 1000):
            continue
        # Selling base receives bid units of quote. To convert quote back to
        # base, buying base costs ask quote units.
        graph.setdefault(base_id, []).append((quote_id, bid))
        graph.setdefault(quote_id, []).append((base_id, 1.0 / ask))

    queue = deque([(source_asset_id, 1.0)])
    seen = {source_asset_id}
    while queue:
        asset_id, factor = queue.popleft()
        for next_asset, rate in graph.get(asset_id, []):
            if next_asset in seen:
                continue
            converted = factor * rate
            if next_asset == deposit_asset_id:
                if math.isfinite(converted) and converted > 0:
                    return converted
                raise ValueError("Currency conversion produced an invalid rate.")
            seen.add(next_asset)
            queue.append((next_asset, converted))
    raise ValueError("No fresh cTrader quote-conversion path exists from quote currency to account currency.")


def build_order_plan(
    *,
    symbol: str,
    side: str,
    bid: float,
    ask: float,
    atr: float,
    balance: float,
    user_risk_ceiling_pct: float,
    ai_multiplier: float,
    quote_to_deposit: float,
    symbol_meta: dict,
    stop_atr: float = 1.5,
    reward_risk: float = 2.0,
    max_risk_pct_hard_cap: float = 0.25,
    execution_cost_buffer: float = 1.15,
) -> OrderPlan:
    """Create a bounded market-order plan; never round up beyond risk budget."""
    side = str(side).upper()
    if side not in {"BUY", "SELL"}:
        raise ValueError("Trade side must be BUY or SELL.")
    vals = (bid, ask, atr, balance, user_risk_ceiling_pct, ai_multiplier, quote_to_deposit, stop_atr, reward_risk, execution_cost_buffer)
    if not all(math.isfinite(float(v)) for v in vals):
        raise ValueError("Order inputs must be finite numbers.")
    if bid <= 0 or ask < bid or atr <= 0 or balance <= 0 or quote_to_deposit <= 0:
        raise ValueError("Market quote, ATR, balance or conversion rate is invalid.")
    if not 0.05 <= user_risk_ceiling_pct <= max_risk_pct_hard_cap:
        raise ValueError(f"Demo auto-trading risk ceiling is capped at {max_risk_pct_hard_cap:.2f}%.")
    if not 0.0 <= ai_multiplier <= 1.0:
        raise ValueError("AI risk multiplier must be between zero and one.")
    if ai_multiplier <= 0:
        raise ValueError("AI risk multiplier is zero; entry blocked.")
    if execution_cost_buffer < 1.0 or execution_cost_buffer > 2.0:
        raise ValueError("Execution cost buffer must be between 1.00 and 2.00.")

    try:
        digits = int(symbol_meta["digits"])
        pip_position = int(symbol_meta["pip_position"])
        min_volume = int(symbol_meta["min_volume"])
        step_volume = int(symbol_meta["step_volume"])
        max_volume = int(symbol_meta["max_volume"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Broker symbol contract metadata is incomplete.") from exc
    if digits < 0 or pip_position < 0 or min_volume <= 0 or step_volume <= 0 or max_volume < min_volume:
        raise ValueError("Broker volume or price metadata is invalid.")

    pip_size = 10.0 ** (-pip_position)
    spread_pips = (ask - bid) / pip_size
    spread_cap = 30.0 if symbol.upper() == "XAUUSD" else 3.0
    if spread_pips > spread_cap:
        raise ValueError(f"Spread is too wide ({spread_pips:.2f} pips; limit {spread_cap:.2f}).")

    stop_distance = float(atr) * float(stop_atr)
    if not math.isfinite(stop_distance) or stop_distance <= 0:
        raise ValueError("Calculated stop distance is invalid.")
    risk_budget = float(balance) * min(float(user_risk_ceiling_pct), max_risk_pct_hard_cap) / 100.0 * float(ai_multiplier)
    # P/L for a base-asset quantity is price movement × base quantity, then
    # converted from quote currency to the account deposit currency.
    raw_base_units = risk_budget / (stop_distance * float(quote_to_deposit) * float(execution_cost_buffer))
    raw_volume_cents = int(math.floor(raw_base_units * 100.0))
    volume_cents = (raw_volume_cents // step_volume) * step_volume
    if volume_cents < min_volume:
        raise ValueError("Broker minimum volume would exceed the allowed monetary risk; order blocked.")
    volume_cents = min(volume_cents, max_volume)
    base_units = volume_cents / 100.0
    estimated_loss = base_units * stop_distance * float(quote_to_deposit) * float(execution_cost_buffer)
    if estimated_loss > risk_budget + max(0.000001, risk_budget * 1e-9):
        raise ValueError("Rounded broker volume exceeds the monetary risk budget; order blocked.")

    entry = float(ask if side == "BUY" else bid)
    sign = 1.0 if side == "BUY" else -1.0
    stop_loss = round(entry - sign * stop_distance, digits)
    take_profit = round(entry + sign * stop_distance * reward_risk, digits)
    if stop_loss <= 0 or take_profit <= 0:
        raise ValueError("Calculated protection prices are invalid.")
    return OrderPlan(
        symbol=symbol.upper(), side=side, volume_cents=volume_cents,
        entry=entry, stop_loss=stop_loss, take_profit=take_profit,
        stop_distance=stop_distance, risk_budget=risk_budget,
        estimated_loss=estimated_loss, quote_to_deposit=float(quote_to_deposit),
        spread_pips=spread_pips,
    )


def require_demo_trading_ready(context: dict) -> None:
    """Fail closed unless a trading-authorised DEMO account is connected."""
    if context.get("is_live") is not False:
        raise PermissionError("This build is restricted to cTrader DEMO accounts; live accounts are refused.")
    if not context.get("connected"):
        raise ConnectionError("cTrader is not connected.")
    if not context.get("trading_permission"):
        raise PermissionError("Trading permission is missing. Re-authorise cTrader with the trading scope.")
    if context.get("access_rights") != 0:
        raise PermissionError("The cTrader account does not report FULL_ACCESS permissions. Account-level trading access is not enabled; no order is permitted.")
    if not context.get("account_id"):
        raise PermissionError("No authenticated demo account is selected.")


def require_demo_monitor_ready(context: dict) -> None:
    """Require a connected trading-authorised DEMO session for safety monitoring.

    CLOSE_ONLY is accepted here because a daily-loss/emergency close must still
    be possible if the broker changes the account to close-only access.
    """
    if context.get("is_live") is not False:
        raise PermissionError("This build is restricted to cTrader DEMO accounts.")
    if not context.get("connected"):
        raise ConnectionError("cTrader DEMO is not connected; broker-side stops remain in place.")
    if not context.get("trading_permission"):
        raise PermissionError("The cTrader token lacks trading permission; position-closing requests are unavailable.")
    if context.get("access_rights") not in (0, 1):
        raise PermissionError("The cTrader account currently reports NO_TRADING rights; contact the broker and inspect open positions.")
    if not context.get("account_id"):
        raise PermissionError("No authenticated cTrader DEMO account is selected.")


def adverse_fill_slippage(
    side: str, requested_entry: float, actual_entry: float,
    bid: float, ask: float, pip_size: float,
    *, spread_multiple: float = 2.0, minimum_pips: float = 3.0,
) -> tuple[float, float]:
    """Return adverse slippage and its fail-closed price limit.

    Favourable fills are reported as zero adverse slippage. A fill beyond the
    larger of two quoted spreads or three pips is rejected by the caller.
    """
    side = str(side).upper()
    values = (requested_entry, actual_entry, bid, ask, pip_size, spread_multiple, minimum_pips)
    if side not in {"BUY", "SELL"}:
        raise ValueError("Fill side must be BUY or SELL.")
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError("Fill slippage inputs must be finite.")
    if requested_entry <= 0 or actual_entry <= 0 or bid <= 0 or ask < bid or pip_size <= 0:
        raise ValueError("Fill slippage prices or pip size are invalid.")
    if spread_multiple <= 0 or minimum_pips <= 0:
        raise ValueError("Fill slippage limits must be positive.")
    adverse = (actual_entry - requested_entry) if side == "BUY" else (requested_entry - actual_entry)
    adverse = max(0.0, float(adverse))
    limit = max((float(ask) - float(bid)) * float(spread_multiple), float(pip_size) * float(minimum_pips))
    return adverse, limit
