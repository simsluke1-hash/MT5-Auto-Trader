"""Throttled, resumable cTrader trendbar downloader (read-only)."""
from __future__ import annotations
import threading
import time
from datetime import datetime, timedelta, timezone
from PySide6.QtCore import QThread, Signal
from data.history_config import WINDOW_DAYS, SUPPORTED_TIMEFRAMES


class HistoricalDownloadWorker(QThread):
    progress = Signal(str, int, int)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, session, store, symbols, timeframe, years, parent=None):
        super().__init__(parent)
        self.session = session
        self.store = store
        self.symbols = list(symbols)
        self.timeframe = timeframe
        self.years = int(years)
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            if self.timeframe not in WINDOW_DAYS:
                raise ValueError("Unsupported timeframe selected.")
            if not self.session or not getattr(self.session, "account_id", None):
                raise RuntimeError("Connect and authenticate your cTrader demo account before downloading history.")
            total_saved = 0
            completed_symbols = []
            now = datetime.now(timezone.utc)
            base_target_from = int((now - timedelta(days=365 * self.years)).timestamp() * 1000)
            base_target_to = int(now.timestamp() * 1000)
            window_ms = WINDOW_DAYS[self.timeframe] * 86_400_000

            for symbol_index, symbol in enumerate(self.symbols):
                if self._cancel.is_set():
                    break
                # Each instrument has its own immutable requested range and resume cursor.
                target_from = base_target_from
                target_to = base_target_to
                job = self.store.get_history_job(symbol, self.timeframe)
                if job and abs(int(job[0]) - base_target_from) < 31 * 86_400_000:
                    # Reuse the original target range so a cancelled multi-hour
                    # download can resume after restarting the application.
                    target_from, target_to, cursor_to = int(job[0]), int(job[1]), int(job[2])
                    self.progress.emit(f"{symbol} {self.timeframe}: resuming saved download position", total_saved, len(self.symbols))
                else:
                    cursor_to = target_to
                    self.store.save_history_job(symbol, self.timeframe, target_from, target_to, cursor_to)

                pages_for_symbol = 0
                while cursor_to > target_from and not self._cancel.is_set():
                    window_start = max(target_from, cursor_to - window_ms)
                    request_to = cursor_to
                    response = self.session.request_trendbars(
                        symbol, self.timeframe, window_start, request_to, count=1000
                    ).result(timeout=60)
                    bars = response.get("bars", [])
                    if not bars:
                        # No more bars in this window; move into the previous window.
                        cursor_to = window_start - 1
                        self.store.save_history_job(symbol, self.timeframe, target_from, target_to, cursor_to)
                        self.progress.emit(f"{symbol} {self.timeframe}: no bars in this interval; moving back", total_saved, len(self.symbols))
                        time.sleep(0.25)
                        continue

                    saved = self.store.save_candles(symbol, self.timeframe, bars)
                    total_saved += saved
                    pages_for_symbol += 1
                    oldest_ms = min(int(bar["time_ms"]) for bar in bars)
                    has_more = bool(response.get("has_more"))
                    if has_more:
                        next_to = oldest_ms - 1
                        if next_to >= cursor_to:
                            raise RuntimeError(f"cTrader returned a non-advancing history page for {symbol} {self.timeframe}.")
                        cursor_to = next_to
                    else:
                        cursor_to = window_start - 1
                    self.store.save_history_job(symbol, self.timeframe, target_from, target_to, cursor_to)
                    self.progress.emit(
                        f"{symbol} {self.timeframe}: processed {total_saved:,} candle rows in this run; {pages_for_symbol:,} API pages",
                        total_saved, len(self.symbols)
                    )
                    # Historical Open API requests are limited to five per second per connection.
                    time.sleep(0.25)

                if not self._cancel.is_set():
                    self.store.clear_history_job(symbol, self.timeframe)
                    completed_symbols.append(symbol)

            stats = self.store.candle_stats(timeframe=self.timeframe)
            self.completed.emit({"saved_this_run": total_saved, "symbols_completed": completed_symbols,
                                 "cancelled": self._cancel.is_set(), "stats": stats})
        except Exception as exc:
            self.failed.emit(str(exc))
