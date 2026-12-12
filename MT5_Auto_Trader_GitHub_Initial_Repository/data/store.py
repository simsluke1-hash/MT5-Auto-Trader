"""Persistent application data stored outside the install directory."""
import os, sqlite3, shutil
from pathlib import Path

APP_DATA_DIR = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'MT5AutoTrader'
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
(APP_DATA_DIR / 'imports').mkdir(exist_ok=True)
(APP_DATA_DIR / 'exports').mkdir(exist_ok=True)
(APP_DATA_DIR / 'automatic_backups').mkdir(exist_ok=True)
DB_PATH = APP_DATA_DIR / 'trading_journal.db'

class Store:
    def __init__(self, path=DB_PATH):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        legacy = Path(__file__).resolve().parent / 'trading_journal.db'
        if Path(self.path).resolve() != legacy.resolve() and not Path(self.path).exists() and legacy.exists():
            shutil.copy2(legacy, self.path)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, level TEXT NOT NULL, category TEXT NOT NULL, message TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS backtests (id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, symbol TEXT, timeframe TEXT, file_name TEXT, trades INTEGER, win_rate REAL, net_pnl REAL, max_drawdown REAL, profit_factor REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS quotes (id INTEGER PRIMARY KEY, received_at TEXT NOT NULL, symbol TEXT NOT NULL, bid REAL, ask REAL, mid REAL)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_quotes_symbol_time ON quotes(symbol, received_at)")
    def connect(self):
        return sqlite3.connect(self.path, timeout=10)
    def log(self, level, category, message):
        with self.connect() as db:
            db.execute("INSERT INTO events(level,category,message) VALUES(?,?,?)", (level,category,message))
    def save_backtest(self, symbol, timeframe, file_name, result):
        with self.connect() as db:
            db.execute("INSERT INTO backtests(symbol,timeframe,file_name,trades,win_rate,net_pnl,max_drawdown,profit_factor) VALUES(?,?,?,?,?,?,?,?)",
                (symbol,timeframe,file_name,result['trades'],result['win_rate'],result['net_pnl'],result['max_drawdown_pct'],result['profit_factor']))
    def save_quote(self, symbol, bid, ask, received_at):
        mid = ((bid + ask) / 2) if bid is not None and ask is not None else (bid if bid is not None else ask)
        with self.connect() as db:
            db.execute("INSERT INTO quotes(received_at,symbol,bid,ask,mid) VALUES(?,?,?,?,?)", (received_at,symbol,bid,ask,mid))
    def recent_quotes(self, symbol, limit=500):
        with self.connect() as db:
            return db.execute("SELECT received_at,mid FROM (SELECT received_at,mid,id FROM quotes WHERE symbol=? ORDER BY id DESC LIMIT ?) ORDER BY id", (symbol,limit)).fetchall()
    def latest_quote(self, symbol):
        with self.connect() as db:
            return db.execute("SELECT received_at,bid,ask FROM quotes WHERE symbol=? ORDER BY id DESC LIMIT 1", (symbol,)).fetchone()
