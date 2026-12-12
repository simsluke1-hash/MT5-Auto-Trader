"""Background workers for Ollama actions so local model downloads never block Qt."""
from __future__ import annotations
from PySide6.QtCore import QThread, Signal
from pathlib import Path
import os
from ai import ollama_client
from ai.risk_advisor import build_market_features, assess_with_ollama, effective_ai_risk


class OllamaWorker(QThread):
    progress = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, task: str, model: str = "", store=None, symbol="XAUUSD", timeframe="M5", risk_ceiling=0.25, automatic=False, parent=None):
        super().__init__(parent)
        self.task = task
        self.model = model
        self.store = store
        self.symbol = symbol
        self.timeframe = timeframe
        self.risk_ceiling = float(risk_ceiling)
        self.automatic = bool(automatic)

    def run(self):
        try:
            if self.task == "status":
                self.succeeded.emit(ollama_client.start_server_if_needed())
            elif self.task == "pull":
                # Start the local server automatically before pulling a model.
                ollama_client.start_server_if_needed()
                result = ollama_client.pull_model(self.model, self.progress.emit)
                self.succeeded.emit(result)
            elif self.task == "test":
                ollama_client.start_server_if_needed()
                text = ollama_client.test_model(self.model)
                self.succeeded.emit({"task": "test", "response": text})
            elif self.task == "latest":
                self.succeeded.emit(ollama_client.latest_release())
            elif self.task == "download_installer":
                data_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MT5AutoTrader" / "downloads"
                path = ollama_client.download_official_installer(data_root, self.progress.emit)
                self.succeeded.emit({"task": "download_installer", "path": str(path)})
            elif self.task == "risk":
                if self.store is None:
                    raise RuntimeError("Local historical data store is unavailable.")
                ollama_client.start_server_if_needed()
                # Use up to 20,000 of the most recent locally stored candles to
                # build a richer multi-horizon feature summary without sending
                # a huge raw candle series into the model context.
                candles = self.store.load_merged_candles(self.symbol, self.timeframe, limit=20_000)
                features = build_market_features(candles)
                result = assess_with_ollama(self.model, features)
                effective = effective_ai_risk(self.risk_ceiling, result)
                self.store.save_ai_assessment(self.model, self.symbol, self.timeframe, result, features)
                import time
                self.succeeded.emit({"task": "risk", "symbol": self.symbol, "timeframe": self.timeframe,
                                     "features": features, "assessment": result,
                                     "effective_risk_pct": effective, "ceiling_pct": self.risk_ceiling,
                                     "automatic": self.automatic,
                                     "last_candle_time_ms": int(candles[-1]["time_ms"]),
                                     "assessed_at_ms": int(time.time() * 1000)})
            else:
                raise ValueError(f"Unknown Ollama task: {self.task}")
        except Exception as exc:
            self.failed.emit(str(exc))
