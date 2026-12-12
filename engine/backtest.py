from __future__ import annotations
import pandas as pd
from engine.strategy import add_indicators, generate_signal


def run_backtest(csv_path: str, risk_pct: float = 0.5, initial_balance: float = 10_000.0, stop_atr: float = 1.5, reward_risk: float = 2.0) -> dict:
    """Bar-by-bar single-position research backtest. Assumes stop/target intrabar order conservatively: stop first if both touched."""
    if not 0 < risk_pct <= 1.0:
        raise ValueError("Risk must be greater than 0 and no more than 1% for this research build")
    df = add_indicators(pd.read_csv(csv_path))
    balance = initial_balance
    equity_peak = balance
    max_drawdown = 0.0
    trades = []
    position = None
    warmup = 60
    for i in range(warmup, len(df)):
        row = df.iloc[i]
        if position:
            exit_price = None
            reason = ""
            if position["side"] == "BUY":
                if row.low <= position["stop"]:
                    exit_price, reason = position["stop"], "STOP"
                elif row.high >= position["target"]:
                    exit_price, reason = position["target"], "TARGET"
            else:
                if row.high >= position["stop"]:
                    exit_price, reason = position["stop"], "STOP"
                elif row.low <= position["target"]:
                    exit_price, reason = position["target"], "TARGET"
            if exit_price is not None:
                pnl = (exit_price - position["entry"]) * position["units"] * (1 if position["side"] == "BUY" else -1)
                balance += pnl
                trades.append({"side": position["side"], "entry": position["entry"], "exit": exit_price, "pnl": pnl, "reason": reason})
                position = None
        if position is None:
            side = generate_signal(row)
            atr = float(row.atr) if pd.notna(row.atr) else 0
            if side != "FLAT" and atr > 0:
                entry = float(row.close)
                stop_distance = atr * stop_atr
                risk_cash = balance * risk_pct / 100
                units = risk_cash / stop_distance
                sign = 1 if side == "BUY" else -1
                position = {"side": side, "entry": entry, "units": units, "stop": entry - sign * stop_distance, "target": entry + sign * stop_distance * reward_risk}
        equity_peak = max(equity_peak, balance)
        if equity_peak:
            max_drawdown = max(max_drawdown, (equity_peak - balance) / equity_peak * 100)
    wins = sum(t["pnl"] > 0 for t in trades)
    gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    return {"initial_balance": initial_balance, "final_balance": balance, "net_pnl": balance - initial_balance,
            "trades": len(trades), "win_rate": (wins / len(trades) * 100) if trades else 0,
            "profit_factor": (gross_profit / gross_loss) if gross_loss else (float("inf") if gross_profit else 0),
            "max_drawdown_pct": max_drawdown, "trade_log": trades,
            "warning": "Research-only: excludes spread, commission, slippage, swap, latency and partial fills. Open positions at end are not force-closed."}
