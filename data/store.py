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
            db.execute("""CREATE TABLE IF NOT EXISTS candles (
                symbol TEXT NOT NULL, timeframe TEXT NOT NULL, open_time_ms INTEGER NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                volume INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'cTrader',
                PRIMARY KEY(symbol, timeframe, open_time_ms, source))""")
            # Older releases keyed candles only by symbol/timeframe/time. Migrate
            # that table so independent providers can coexist without silently
            # overwriting one another's history.
            candle_info = db.execute("PRAGMA table_info(candles)").fetchall()
            candle_pk = {row[1] for row in candle_info if int(row[5]) > 0}
            if "source" not in candle_pk:
                db.execute("DROP INDEX IF EXISTS idx_candles_symbol_tf_time")
                db.execute("ALTER TABLE candles RENAME TO candles_legacy_source_key")
                db.execute("""CREATE TABLE candles (
                    symbol TEXT NOT NULL, timeframe TEXT NOT NULL, open_time_ms INTEGER NOT NULL,
                    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                    volume INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'cTrader',
                    PRIMARY KEY(symbol, timeframe, open_time_ms, source))""")
                db.execute("""INSERT OR IGNORE INTO candles
                    (symbol,timeframe,open_time_ms,open,high,low,close,volume,source)
                    SELECT symbol,timeframe,open_time_ms,open,high,low,close,volume,source
                    FROM candles_legacy_source_key""")
                db.execute("DROP TABLE candles_legacy_source_key")
            db.execute("CREATE INDEX IF NOT EXISTS idx_candles_symbol_tf_time ON candles(symbol, timeframe, open_time_ms)")
            db.execute("""CREATE TABLE IF NOT EXISTS history_jobs (
                symbol TEXT NOT NULL, timeframe TEXT NOT NULL, from_ms INTEGER NOT NULL,
                to_ms INTEGER NOT NULL, next_to_ms INTEGER NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(symbol, timeframe))""")
            db.execute("""CREATE TABLE IF NOT EXISTS ai_assessments (
                id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, model TEXT NOT NULL,
                symbol TEXT NOT NULL, timeframe TEXT NOT NULL, risk_multiplier REAL NOT NULL,
                market_regime TEXT NOT NULL, risk_note TEXT NOT NULL, features_json TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS demo_day_guard (
                account_id TEXT NOT NULL, day_utc TEXT NOT NULL, start_balance REAL NOT NULL,
                trades_count INTEGER NOT NULL DEFAULT 0, locked INTEGER NOT NULL DEFAULT 0,
                lock_reason TEXT NOT NULL DEFAULT '', updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(account_id, day_utc))""")
            db.execute("""CREATE TABLE IF NOT EXISTS demo_trade_ledger (
                id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                account_id TEXT NOT NULL, day_utc TEXT NOT NULL, symbol TEXT NOT NULL,
                side TEXT NOT NULL, volume_cents INTEGER NOT NULL, position_id TEXT,
                entry_price REAL, stop_loss REAL, take_profit REAL, risk_budget REAL,
                estimated_loss REAL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""")
            db.execute("""CREATE TABLE IF NOT EXISTS demo_trade_intents (
                id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                account_id TEXT NOT NULL, symbol TEXT NOT NULL, candle_time_ms INTEGER NOT NULL,
                client_label TEXT NOT NULL UNIQUE, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                UNIQUE(account_id, symbol, candle_time_ms))""")
    def connect(self):
        return sqlite3.connect(self.path, timeout=10)
    def log(self, level, category, message):
        with self.connect() as db:
            db.execute("INSERT INTO events(level,category,message) VALUES(?,?,?)", (level,category,message))
    def save_backtest(self, symbol, timeframe, file_name, result):
        with self.connect() as db:
            db.execute("INSERT INTO backtests(symbol,timeframe,file_name,trades,win_rate,net_pnl,max_drawdown,profit_factor) VALUES(?,?,?,?,?,?,?,?)",
                (symbol,timeframe,file_name,result['trades'],result['win_rate'],result['net_pnl'],result['max_drawdown_pct'],result['profit_factor']))
    def get_demo_day_state(self, account_id: str, day_utc: str, current_balance: float) -> dict:
        """Persist the balance baseline and limits for one demo account/UTC day."""
        account_id = str(account_id); day_utc = str(day_utc); current_balance = float(current_balance)
        if current_balance <= 0:
            raise ValueError("Demo account balance must be positive.")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO demo_day_guard(account_id,day_utc,start_balance) VALUES(?,?,?)",
                       (account_id, day_utc, current_balance))
            row = db.execute("SELECT start_balance,trades_count,locked,lock_reason FROM demo_day_guard WHERE account_id=? AND day_utc=?",
                             (account_id, day_utc)).fetchone()
        return {"start_balance": float(row[0]), "trades_count": int(row[1]),
                "locked": bool(row[2]), "lock_reason": str(row[3] or "")}

    def increment_demo_trade_count(self, account_id: str, day_utc: str) -> int:
        with self.connect() as db:
            db.execute("UPDATE demo_day_guard SET trades_count=trades_count+1,updated_at=CURRENT_TIMESTAMP WHERE account_id=? AND day_utc=?",
                       (str(account_id), str(day_utc)))
            row = db.execute("SELECT trades_count FROM demo_day_guard WHERE account_id=? AND day_utc=?",
                             (str(account_id), str(day_utc))).fetchone()
        if not row:
            raise RuntimeError("Demo daily guard record is missing.")
        return int(row[0])

    def lock_demo_day(self, account_id: str, day_utc: str, reason: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE demo_day_guard SET locked=1,lock_reason=?,updated_at=CURRENT_TIMESTAMP WHERE account_id=? AND day_utc=?",
                       (str(reason)[:500], str(account_id), str(day_utc)))

    def record_demo_trade(self, account_id: str, day_utc: str, plan: dict, position_id=None, status="FILLED", note="") -> None:
        with self.connect() as db:
            db.execute("""INSERT INTO demo_trade_ledger(account_id,day_utc,symbol,side,volume_cents,position_id,
                entry_price,stop_loss,take_profit,risk_budget,estimated_loss,status,note)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (str(account_id), str(day_utc), str(plan["symbol"]), str(plan["side"]), int(plan["volume_cents"]),
                 str(position_id) if position_id is not None else None, float(plan["entry"]),
                 float(plan["stop_loss"]), float(plan["take_profit"]), float(plan["risk_budget"]),
                 float(plan["estimated_loss"]), str(status), str(note)[:500]))

    def sync_demo_trade_status(self, account_id: str, open_position_ids: set[int]) -> int:
        """Mark protected bot trades as broker-closed when they disappear from reconciliation."""
        account_id = str(account_id)
        open_ids = {str(int(value)) for value in open_position_ids if int(value) > 0}
        with self.connect() as db:
            rows = db.execute("SELECT id,position_id FROM demo_trade_ledger WHERE account_id=? AND status='OPEN_PROTECTED'",
                              (account_id,)).fetchall()
            changed = 0
            for row_id, position_id in rows:
                if str(position_id or "") not in open_ids:
                    db.execute("UPDATE demo_trade_ledger SET status='CLOSED_RECONCILED',note=substr(note || ' | Broker reconciliation no longer reports this position; realised deal P/L not yet imported.',1,500) WHERE id=?",
                               (row_id,))
                    changed += 1
        return changed

    def create_demo_intent(self, account_id: str, symbol: str, candle_time_ms: int, client_label: str) -> bool:
        """Create an idempotency guard before sending an order. Never auto-retry an existing intent."""
        try:
            with self.connect() as db:
                db.execute("""INSERT INTO demo_trade_intents(account_id,symbol,candle_time_ms,client_label,status)
                    VALUES(?,?,?,?, 'PREFLIGHT')""", (str(account_id), str(symbol), int(candle_time_ms), str(client_label)))
            return True
        except sqlite3.IntegrityError:
            return False

    def update_demo_intent(self, client_label: str, status: str, detail: str = "") -> None:
        with self.connect() as db:
            db.execute("""UPDATE demo_trade_intents SET status=?,detail=? WHERE client_label=?""",
                       (str(status)[:40], str(detail)[:500], str(client_label)))

    def has_demo_intent(self, account_id: str, symbol: str, candle_time_ms: int) -> bool:
        with self.connect() as db:
            row = db.execute("""SELECT 1 FROM demo_trade_intents WHERE account_id=? AND symbol=? AND candle_time_ms=?""",
                             (str(account_id), str(symbol), int(candle_time_ms))).fetchone()
        return row is not None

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

    def save_candles(self, symbol, timeframe, candles):
        """Idempotently store cTrader OHLC candles; duplicate timestamps are replaced."""
        rows = [(symbol, timeframe, int(c["time_ms"]), float(c["open"]), float(c["high"]),
                 float(c["low"]), float(c["close"]), int(c.get("volume", 0)), c.get("source", "cTrader"))
                for c in candles]
        if not rows:
            return 0
        with self.connect() as db:
            db.executemany("""INSERT OR REPLACE INTO candles
                (symbol,timeframe,open_time_ms,open,high,low,close,volume,source)
                VALUES(?,?,?,?,?,?,?,?,?)""", rows)
        return len(rows)

    def candle_stats(self, symbol=None, timeframe=None):
        sql = "SELECT symbol,timeframe,source,COUNT(*),MIN(open_time_ms),MAX(open_time_ms) FROM candles"
        clauses, args = [], []
        if symbol:
            clauses.append("symbol=?"); args.append(symbol)
        if timeframe:
            clauses.append("timeframe=?"); args.append(timeframe)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " GROUP BY symbol,timeframe,source ORDER BY symbol,timeframe,source"
        with self.connect() as db:
            return db.execute(sql, args).fetchall()

    def load_candles(self, symbol, timeframe, limit=1000, source=None):
        with self.connect() as db:
            if source is None:
                preferred = db.execute("""SELECT source FROM candles WHERE symbol=? AND timeframe=?
                    GROUP BY source ORDER BY CASE WHEN source LIKE 'Dukascopy%' THEN 0 ELSE 1 END,
                    COUNT(*) DESC LIMIT 1""", (symbol, timeframe)).fetchone()
                source = preferred[0] if preferred else None
            if source is None:
                rows = []
            else:
                rows = db.execute("""SELECT open_time_ms,open,high,low,close,volume,source
                    FROM candles WHERE symbol=? AND timeframe=? AND source=?
                    ORDER BY open_time_ms DESC LIMIT ?""",
                    (symbol, timeframe, source, int(limit))).fetchall()
        rows.reverse()
        return [{"time_ms": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5], "source": r[6]} for r in rows]

    def load_merged_candles(self, symbol, timeframe, limit=1000):
        """Merge Dukascopy historical bars with cTrader live bars by timestamp.

        When feeds contain the same candle timestamp, the cTrader live-mid bar
        takes precedence. The original source remains attached to every row.
        This is a chart/research merge, not a claim that the two feeds are identical.
        """
        limit = max(1, min(int(limit), 50_000))
        with self.connect() as db:
            rows = db.execute("""SELECT open_time_ms,open,high,low,close,volume,source
                FROM candles WHERE symbol=? AND timeframe=?
                AND (source LIKE 'Dukascopy%' OR source='cTrader live mid')
                ORDER BY open_time_ms DESC LIMIT ?""",
                (symbol, timeframe, limit * 2)).fetchall()
        merged = {}
        for row in rows:
            stamp = int(row[0])
            record = {"time_ms": stamp, "open": row[1], "high": row[2], "low": row[3],
                      "close": row[4], "volume": row[5], "source": row[6]}
            existing = merged.get(stamp)
            if existing is None or record["source"] == "cTrader live mid":
                merged[stamp] = record
        ordered = [merged[k] for k in sorted(merged)]
        return ordered[-limit:]

    def candle_summary(self, timeframe="M5"):
        """Return per-symbol unique candle counts and coverage across merged sources."""
        with self.connect() as db:
            rows = db.execute("""SELECT symbol,timeframe,COUNT(DISTINCT open_time_ms),
                MIN(open_time_ms),MAX(open_time_ms),GROUP_CONCAT(DISTINCT source)
                FROM candles WHERE timeframe=? AND (source LIKE 'Dukascopy%' OR source='cTrader live mid')
                GROUP BY symbol,timeframe ORDER BY symbol""", (timeframe,)).fetchall()
        return rows

    def get_history_job(self, symbol, timeframe):
        with self.connect() as db:
            return db.execute("SELECT from_ms,to_ms,next_to_ms FROM history_jobs WHERE symbol=? AND timeframe=?",
                              (symbol, timeframe)).fetchone()

    def save_history_job(self, symbol, timeframe, from_ms, to_ms, next_to_ms):
        with self.connect() as db:
            db.execute("""INSERT OR REPLACE INTO history_jobs(symbol,timeframe,from_ms,to_ms,next_to_ms,updated_at)
                VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)""", (symbol,timeframe,int(from_ms),int(to_ms),int(next_to_ms)))

    def clear_history_job(self, symbol, timeframe):
        with self.connect() as db:
            db.execute("DELETE FROM history_jobs WHERE symbol=? AND timeframe=?", (symbol,timeframe))

    def save_ai_assessment(self, model, symbol, timeframe, result, features):
        import json
        with self.connect() as db:
            db.execute("""INSERT INTO ai_assessments(model,symbol,timeframe,risk_multiplier,market_regime,risk_note,features_json)
                VALUES(?,?,?,?,?,?,?)""", (model,symbol,timeframe,float(result["risk_multiplier"]),
                str(result["market_regime"]),str(result["risk_note"]),json.dumps(features,sort_keys=True)))

    def latest_ai_assessment(self, symbol=None):
        sql = "SELECT created_at,model,symbol,timeframe,risk_multiplier,market_regime,risk_note FROM ai_assessments"
        args = []
        if symbol:
            sql += " WHERE symbol=?"; args.append(symbol)
        sql += " ORDER BY id DESC LIMIT 1"
        with self.connect() as db:
            return db.execute(sql,args).fetchone()
