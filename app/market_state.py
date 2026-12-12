from datetime import datetime, timezone


def quote_age_label(stamp: str | None, now: datetime | None = None) -> str:
    if not stamp:
        return "No quote"
    now = now or datetime.now(timezone.utc)
    dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    seconds = max(0, int((now - dt.astimezone(timezone.utc)).total_seconds()))
    if seconds < 60: return f"{seconds}s"
    if seconds < 3600: return f"{seconds // 60}m"
    if seconds < 86400: return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def is_weekend_closure(now: datetime | None = None) -> bool:
    """Typical FX/metal weekend closure estimate; broker holidays can differ."""
    now = now or datetime.now(timezone.utc)
    weekday, hour = now.weekday(), now.hour
    return weekday == 5 or (weekday == 6 and hour < 22) or (weekday == 4 and hour >= 22)


def market_feed_label(has_live_tick: bool, has_saved_quote: bool,
                      now: datetime | None = None, connected: bool = False) -> str:
    if has_live_tick:
        return "LIVE • RECEIVING PRICE UPDATES"
    if is_weekend_closure(now) and has_saved_quote:
        return "MARKET CLOSED • LAST SESSION PRICES"
    if connected and has_saved_quote:
        return "CONNECTED • AWAITING NEXT PRICE UPDATE"
    if has_saved_quote:
        return "DISCONNECTED • LAST KNOWN PRICES"
    return "WAITING FOR MARKET DATA"
