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

def market_feed_label(has_fresh_tick: bool, has_saved_quote: bool, now: datetime | None = None) -> str:
    if has_fresh_tick: return "LIVE • RECEIVING QUOTES"
    if not has_saved_quote: return "WAITING FOR MARKET DATA"
    now = now or datetime.now(timezone.utc)
    if now.weekday() == 5 or (now.weekday() == 6 and now.hour < 22):
        return "MARKET CLOSED / WEEKEND • LAST KNOWN PRICES"
    return "NO RECENT TICKS • LAST KNOWN PRICES"
