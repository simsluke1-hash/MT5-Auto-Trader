"""Resumable Dukascopy historical data downloader (research feed, read-only)."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.dukascopy_history import dataframe_to_candles, source_plan
from data.store import APP_DATA_DIR


class DukascopyHistoryWorker(QThread):
    progress = Signal(str, int, int)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, store, symbols, timeframe, years, parent=None):
        super().__init__(parent)
        self.store = store
        self.symbols = list(symbols)
        self.timeframe = timeframe.upper()
        self.years = int(years)
        self._cancel = threading.Event()
        self._downloader = None
        self.data_dir = APP_DATA_DIR / "historical_sources" / "dukascopy"

    def cancel(self):
        self._cancel.set()
        # Downloader currently exposes cancellation through its internal event.
        # The downloaded chunks are only committed to its manifest when complete,
        # so the next run safely retries any interrupted chunk.
        if self._downloader is not None:
            stop_event = getattr(self._downloader, "_stop", None)
            if stop_event is not None:
                stop_event.set()

    def run(self):
        downloader = None
        try:
            try:
                from dukascopy_downloader import Downloader, load
            except ImportError as exc:
                raise RuntimeError(
                    "The Dukascopy historical-data component is missing from this installation. "
                    "Install the latest MT5 Auto Trader package and try again."
                ) from exc

            source_tf, resample_rule = source_plan(self.timeframe)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            start_date = (datetime.now(timezone.utc).date() - timedelta(days=365 * self.years)).isoformat()
            downloader = Downloader(
                str(self.data_dir), workers=4, rate_limit=5.0,
                max_retries=6, progress=False,
            )
            self._downloader = downloader

            total_series = max(1, len(self.symbols) * 2)
            series_done = 0
            warnings: list[str] = []
            for symbol in self.symbols:
                for side in ("BID", "ASK"):
                    if self._cancel.is_set():
                        break
                    self.progress.emit(
                        f"Dukascopy: downloading {symbol} {source_tf.upper()} {side} from {start_date}",
                        series_done, total_series,
                    )
                    results = downloader.download(
                        [symbol], tf=source_tf, start=start_date, sides=side,
                    )
                    for result in results or []:
                        for _chunk, message in getattr(result, "errors", []) or []:
                            warnings.append(f"{symbol} {side}: {message}")
                    series_done += 1
                    self.progress.emit(
                        f"Dukascopy: finished {symbol} {source_tf.upper()} {side}",
                        series_done, total_series,
                    )
                if self._cancel.is_set():
                    break

            # Import midpoint OHLC into SQLite for charting and AI features.
            # The underlying Parquet store retains separate BID and ASK series
            # for later spread-aware research/backtesting.
            saved = 0
            imported_symbols = []
            for symbol in self.symbols:
                if self._cancel.is_set() and not imported_symbols:
                    # Still inspect local data: a paused job may have completed chunks.
                    pass
                # The downloader's top-level load() expects the canonical code
                # (for example XAU-USD); resolve the application's compact code.
                canonical_code = downloader.instruments.resolve(symbol)
                frame = load(
                    str(self.data_dir), canonical_code, source_tf,
                    start=start_date, side="MID", resample=resample_rule,
                    drop_flat=True,
                )
                candles = dataframe_to_candles(frame, source="Dukascopy MID (BID/ASK)")
                if not candles:
                    continue
                # Keep SQLite writes bounded; full five-year M1 imports can be large.
                for offset in range(0, len(candles), 10_000):
                    saved += self.store.save_candles(
                        symbol, self.timeframe, candles[offset:offset + 10_000]
                    )
                imported_symbols.append(symbol)
                self.progress.emit(
                    f"Imported {len(candles):,} {self.timeframe} midpoint candles for {symbol}",
                    len(imported_symbols), len(self.symbols),
                )

            stats = self.store.candle_stats(timeframe=self.timeframe)
            if not saved and not imported_symbols:
                detail = " | ".join(warnings[:4])
                raise RuntimeError(
                    "Dukascopy returned no usable historical candles for the requested range. "
                    + ("Details: " + detail if detail else "Check the instrument and data feed availability.")
                )
            self.completed.emit({
                "source": "Dukascopy MID (BID/ASK)",
                "saved_this_run": saved,
                "symbols_completed": imported_symbols,
                "cancelled": self._cancel.is_set(),
                "stats": stats,
                "warnings": warnings,
                "start_date": start_date,
                "data_dir": str(self.data_dir),
            })
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self._downloader = None
            if downloader is not None:
                try:
                    downloader.close()
                except Exception:
                    pass
