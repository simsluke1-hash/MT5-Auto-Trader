from __future__ import annotations
import pandas as pd
import numpy as np


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    required = {"time", "open", "high", "low", "close"}
    missing = required.difference(df.columns)
    if missing:
        raise ValueError(f"Missing CSV columns: {', '.join(sorted(missing))}")
    out = df.copy()
    for col in ("open", "high", "low", "close"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    out["ema_fast"] = out["close"].ewm(span=20, adjust=False).mean()
    out["ema_slow"] = out["close"].ewm(span=50, adjust=False).mean()
    delta = out["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out["rsi"] = (100 - (100 / (1 + rs))).fillna(50)
    prev_close = out["close"].shift(1)
    tr = pd.concat([(out["high"] - out["low"]), (out["high"] - prev_close).abs(), (out["low"] - prev_close).abs()], axis=1).max(axis=1)
    out["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return out


def generate_signal(row: pd.Series) -> str:
    if pd.isna(row.get("ema_slow")) or pd.isna(row.get("rsi")):
        return "FLAT"
    if row["ema_fast"] > row["ema_slow"] and 50 <= row["rsi"] <= 68:
        return "BUY"
    if row["ema_fast"] < row["ema_slow"] and 32 <= row["rsi"] <= 50:
        return "SELL"
    return "FLAT"
