from __future__ import annotations
import sys, threading, json, zipfile, shutil, time, re
from datetime import datetime, timezone
from pathlib import Path
import keyring
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QThread, QUrl, QSettings, QMargins, QDateTime
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QFileDialog, QMessageBox, QDoubleSpinBox, QSpinBox,
    QComboBox, QPlainTextEdit, QFormLayout, QSlider, QLineEdit, QGridLayout,
    QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QSizePolicy, QSpacerItem, QProgressBar, QCheckBox
)
from PySide6.QtGui import QDesktopServices, QPainter, QColor, QPen, QFont, QBrush, QPixmap, QIcon
from PySide6.QtCharts import QChart, QChartView, QCandlestickSeries, QCandlestickSet, QDateTimeAxis, QValueAxis
from connectors.ctrader import OAuthCallbackServer, build_authorize_url, exchange_code, DemoApiSession
from data.store import Store, APP_DATA_DIR
from app.update import check_for_update, download_and_launch_update
from app.market_state import quote_age_label, market_feed_label
from engine.backtest import run_backtest
from engine.risk import RiskSettings
from engine.live_candles import LiveCandleAggregator
from engine.dynamic_risk import DynamicRiskController
from data.history_config import SUPPORTED_TIMEFRAMES
from app.dukascopy_worker import DukascopyHistoryWorker
from app.ollama_worker import OllamaWorker
from app.demo_execution_worker import DemoPreflightWorker, DemoExecutionWorker, DemoMonitorWorker

APP_TITLE = "MT5 Auto Trader"
APP_VERSION = "1.6.3"
WATCHLIST = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY")

DARK_STYLE = r"""
QMainWindow, QWidget { background:#080f1b; color:#e7eef8; font-family:'Segoe UI'; font-size:10pt; }
QLabel { background:transparent; border:0; }
QFrame#sidebar { background:#091421; border-right:1px solid #1c3047; }
QFrame#topbar { background:#0b1726; border:1px solid #1b3048; border-radius:13px; }
QFrame#panel, QFrame#metric { background:#101e30; border:1px solid #20364f; border-radius:13px; }
QFrame#metric:hover, QFrame#panel:hover { border-color:#2a5276; }
QFrame#subpanel { background:#0c1928; border:1px solid #1b3047; border-radius:10px; }
QLabel#muted { color:#8fa4bd; }
QLabel#eyebrow, QLabel#metricCaption { color:#8da4bd; font-size:8pt; font-weight:800; letter-spacing:1px; }
QLabel#pageTitle { color:#f4f8ff; font-size:22pt; font-weight:750; }
QLabel#metricValue { color:#f5f8fd; font-size:18pt; font-weight:750; }
QLabel#sectionTitle { color:#e7f0fc; font-size:11pt; font-weight:750; }
QLabel#accent { color:#19b8f5; font-weight:750; }
QLabel#positive { color:#35d49a; font-weight:750; }
QLabel#warning { color:#f1bd68; font-weight:750; }
QLabel#negative { color:#ff6875; font-weight:750; }
QLabel#statusText { color:#d9e7f7; font-size:12pt; font-weight:700; }
QPushButton { background:#14283e; border:1px solid #2b4662; border-radius:8px; padding:9px 13px; color:#eaf3ff; font-weight:650; }
QPushButton:hover { background:#1b3653; border-color:#2d91c5; }
QPushButton:disabled { color:#667b91; background:#101c2a; border-color:#1d2d40; }
QPushButton#primary { background:#087db5; border:1px solid #139bd9; color:white; }
QPushButton#primary:hover { background:#0a91d0; }
QPushButton#danger { background:#632b39; border:1px solid #a84657; color:#fff; }
QPushButton#nav { text-align:left; padding:12px 13px; background:transparent; border:1px solid transparent; color:#9db0c6; }
QPushButton#nav:hover { background:#11253a; color:#f3f8ff; }
QPushButton#nav[active="true"] { background:#10365a; border:1px solid #155b8d; color:#ffffff; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background:#0b1726; border:1px solid #29425e; border-radius:7px; padding:8px 10px; color:#edf5ff; selection-background-color:#087db5; }
QComboBox QAbstractItemView { background:#102033; color:#edf5ff; selection-background-color:#145783; }
QSlider::groove:horizontal { height:7px; background:#243a51; border-radius:3px; }
QSlider::handle:horizontal { background:#18b7f2; width:17px; margin:-5px 0; border-radius:8px; }
QPlainTextEdit { background:#091522; border:1px solid #20364f; border-radius:8px; padding:9px; color:#c8d7e8; }
QTableWidget { background:#0c1928; alternate-background-color:#102033; gridline-color:#1d3148; border:1px solid #20364f; border-radius:9px; selection-background-color:#164d73; outline:0; }
QTableWidget::item { padding:8px 7px; border-bottom:1px solid #172a40; }
QHeaderView::section { background:#14263a; color:#92a9c3; padding:11px 9px; border:0; font-size:8pt; font-weight:800; letter-spacing:.6px; }
QScrollArea { border:0; background:transparent; }
QScrollBar:vertical { background:#0a1624; width:10px; margin:2px; }
QScrollBar::handle:vertical { background:#29435e; min-height:30px; border-radius:4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
"""

class BrokerConnectWorker(QObject):
    status = Signal(str); authorize = Signal(str); finished = Signal(); quote = Signal(dict); session_ready = Signal(object)
    def __init__(self, client_id, client_secret):
        super().__init__(); self.client_id=client_id; self.client_secret=client_secret
    def run(self):
        try:
            callback=OAuthCallbackServer(); callback.start()
            self.authorize.emit(build_authorize_url(self.client_id, "trading"))
            self.status.emit("Waiting for cTrader permission in your browser…")
            code=callback.wait(180)
            self.status.emit("Permission received; exchanging authorisation code…")
            token=exchange_code(self.client_id,self.client_secret,code)
            keyring.set_password("MT5AutoTrader","ctrader_access_token",token["accessToken"])
            if token.get("refreshToken"):
                keyring.set_password("MT5AutoTrader","ctrader_refresh_token",token["refreshToken"])
            self.status.emit("Token stored securely. Connecting to cTrader demo…")
            self.session=DemoApiSession(self.client_id,self.client_secret,token["accessToken"],self.status.emit,self.quote.emit)
            self.session_ready.emit(self.session)
            self.session.start()
        except Exception as exc: self.status.emit("CONNECTION FAILED: " + str(exc))
        self.finished.emit()

def resource_path(relative: str) -> Path:
    """Resolve bundled assets in source and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / relative


class MetricCard(QFrame):
    def __init__(self, caption, value="—", hint=""):
        super().__init__(); self.setObjectName("metric")
        lay=QVBoxLayout(self); lay.setContentsMargins(15,13,15,13); lay.setSpacing(5)
        self.caption=QLabel(caption.upper()); self.caption.setObjectName("metricCaption")
        self.value=QLabel(value); self.value.setObjectName("metricValue")
        self.hint=QLabel(hint); self.hint.setObjectName("muted"); self.hint.setWordWrap(True)
        lay.addWidget(self.caption); lay.addWidget(self.value); lay.addWidget(self.hint)
    def set_value(self, value): self.value.setText(value)
    def set_hint(self, hint): self.hint.setText(hint)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} — Trading Terminal")
        icon_path=resource_path("assets/mt5auto.ico")
        if icon_path.exists(): self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1540, 960); self.setMinimumSize(1180, 760)
        self.store=Store(); self.settings=QSettings("MT5AutoTrader","MT5AutoTrader")
        self.broker_worker=None; self.broker_thread=None; self.ctrader_session=None
        self.price_points={sym:[] for sym in WATCHLIST}; self.price_baseline={}; self.session_baseline={}
        self.last_quote_persist={}; self.last_quote_log={}; self.last_quote_received={}; self.last_market_update_received={}; self.latest_quote_stamp={}
        self.quote_meta={}; self.account_id=None
        self.chart_symbol="XAUUSD"; self.connected=False; self.account_id=None; self.nav_buttons=[]
        self.ctrader_session=None; self.history_worker=None; self.ollama_worker=None
        self.ollama_connected=False; self.ollama_models=[]; self.ollama_version="Not detected"
        self.candle_aggregator = LiveCandleAggregator()
        self.dynamic_risk = DynamicRiskController()
        self.auto_risk_enabled = False  # Explicit opt-in each application session.
        self.ollama_task_automatic = False
        self.pending_auto_risk = None
        self.auto_risk_last_candle = {}
        # Explicit, per-session DEMO execution state. No live-account trading path exists.
        self.demo_bot_running = False
        self.demo_stop_event = threading.Event()
        self.demo_preflight_worker = None
        self.demo_execution_worker = None
        self.demo_monitor_worker = None
        self.demo_preflight_result = None
        self.demo_preflight_at = 0.0
        self.demo_start_after_preflight = False
        self.demo_signal_queue = []
        self.demo_queued = set()
        self.demo_last_queued_candle = {}
        self.demo_monitor_timer = QTimer(self)
        self.demo_monitor_timer.setInterval(10000)
        self.demo_monitor_timer.timeout.connect(self.monitor_demo_account)
        self.setStyleSheet(DARK_STYLE)
        self._build_shell()
        self._build_pages()
        self.log("INFO","SYSTEM",f"Version {APP_VERSION} started. DEMO order execution is available only after trading-scope authorisation, a passed preflight and explicit session consent. Live accounts are refused.")
        self.log_timer=QTimer(self); self.log_timer.timeout.connect(self.refresh_log); self.log_timer.start(2500)
        self.chart_refresh_timer=QTimer(self); self.chart_refresh_timer.setSingleShot(True); self.chart_refresh_timer.setInterval(300); self.chart_refresh_timer.timeout.connect(self.refresh_price_chart)
        self.freshness_timer=QTimer(self); self.freshness_timer.timeout.connect(self.refresh_feed_state); self.freshness_timer.start(5000)
        self.restore_quotes()

    def panel(self, name="panel"):
        f=QFrame(); f.setObjectName(name); return f

    def _build_shell(self):
        root=QWidget(); self.setCentralWidget(root); row=QHBoxLayout(root); row.setContentsMargins(0,0,0,0); row.setSpacing(0)
        self.sidebar=self.panel("sidebar"); self.sidebar.setFixedWidth(218)
        sl=QVBoxLayout(self.sidebar); sl.setContentsMargins(14,20,14,16); sl.setSpacing(8)
        brand=QHBoxLayout(); logo=QLabel(); logo_path=resource_path("assets/mt5auto.png")
        if logo_path.exists(): logo.setPixmap(QPixmap(str(logo_path)).scaled(43,43,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        else: logo.setText("↗"); logo.setObjectName("accent"); logo.setStyleSheet("font-size:31pt;font-weight:900")
        brandname=QLabel("MT5\nAUTO TRADER"); brandname.setStyleSheet("font-size:12pt;font-weight:850;letter-spacing:1px;color:#f3f8ff")
        brand.addWidget(logo); brand.addWidget(brandname); brand.addStretch(); sl.addLayout(brand)
        ver=QLabel(f"PROFESSIONAL TERMINAL  •  v{APP_VERSION}"); ver.setObjectName("muted"); ver.setStyleSheet("font-size:8pt;letter-spacing:.6px"); sl.addWidget(ver)
        sl.addSpacing(20)
        self.stack=QStackedWidget()
        nav_items=[("⌂","Dashboard"),("⌁","Markets"),("⇄","cTrader connection"),("▦","Data Centre"),("✧","AI & Ollama"),("▶","Demo Trading"),("◈","Risk & settings"),("▤","Backtesting"),("◷","Activity log")]
        for idx,(icon,label) in enumerate(nav_items):
            b=QPushButton(f"{icon}    {label}"); b.setObjectName("nav"); b.setMinimumHeight(43); b.setProperty("active",idx==0); b.clicked.connect(lambda checked=False,i=idx:self.navigate(i))
            self.nav_buttons.append(b); sl.addWidget(b)
        sl.addStretch()
        storage=self.panel("subpanel"); storage_l=QVBoxLayout(storage); storage_l.setContentsMargins(12,10,12,10); storage_l.setSpacing(3)
        storage_title=QLabel("LOCAL DATA"); storage_title.setObjectName("eyebrow")
        storage_text=QLabel("Journal, quotes and backups\nstored on this PC"); storage_text.setObjectName("muted"); storage_text.setWordWrap(True)
        storage_l.addWidget(storage_title); storage_l.addWidget(storage_text); sl.addWidget(storage)
        foot=QLabel("DEMO MODE  •  LIVE ACCOUNTS BLOCKED"); foot.setObjectName("muted"); foot.setStyleSheet("font-size:8pt;letter-spacing:.5px;padding:8px 2px")
        sl.addWidget(foot); row.addWidget(self.sidebar)

        content=QWidget(); cl=QVBoxLayout(content); cl.setContentsMargins(21,17,21,15); cl.setSpacing(13)
        top=self.panel("topbar"); th=QHBoxLayout(top); th.setContentsMargins(19,13,19,13); th.setSpacing(9)
        titles=QVBoxLayout(); titles.setSpacing(2); self.page_title=QLabel("Dashboard"); self.page_title.setObjectName("pageTitle")
        self.page_subtitle=QLabel("Market overview, connection health and risk controls."); self.page_subtitle.setObjectName("muted")
        titles.addWidget(self.page_title); titles.addWidget(self.page_subtitle); th.addLayout(titles); th.addStretch()
        self.connection_badge=QLabel("●  NOT CONNECTED"); self.connection_badge.setObjectName("warning"); self.connection_badge.setStyleSheet("padding:9px 12px;border:1px solid #6d5732;border-radius:8px;background:#241e17")
        th.addWidget(self.connection_badge)
        self.update_btn=QPushButton("Check updates"); self.update_btn.clicked.connect(self.check_updates); th.addWidget(self.update_btn)
        self.data_btn=QPushButton("Data folder"); self.data_btn.clicked.connect(self.open_data_folder); th.addWidget(self.data_btn)
        self.backup_btn=QPushButton("Back up"); self.backup_btn.clicked.connect(self.backup_data); th.addWidget(self.backup_btn)
        cl.addWidget(top); cl.addWidget(self.stack,1)
        self.footer=self.panel("topbar"); fl=QHBoxLayout(self.footer); fl.setContentsMargins(14,8,14,8); fl.setSpacing(10)
        self.footer_dot=QLabel("●"); self.footer_dot.setObjectName("warning")
        self.footer_status=QLabel("Waiting for cTrader demo connection"); self.footer_status.setObjectName("muted")
        self.footer_mode=QLabel("DEMO STOPPED"); self.footer_mode.setObjectName("warning")
        fl.addWidget(self.footer_dot); fl.addWidget(self.footer_status); fl.addStretch(); fl.addWidget(self.footer_mode)
        cl.addWidget(self.footer); row.addWidget(content,1)

    def navigate(self,index):
        self.stack.setCurrentIndex(index)
        for i,b in enumerate(self.nav_buttons):
            b.setProperty("active",i==index); b.style().unpolish(b); b.style().polish(b)
        titles=[("Dashboard","Account access, market quotes, data freshness and risk controls."),
                ("Markets","Time-stamped quote monitor and saved price history."),
                ("cTrader connection","Secure cTrader DEMO connection with explicit trading-scope permission."),
                ("Historical Data Centre","Download, resume and inspect local OHLC history from cTrader."),
                ("AI & Ollama","Run a private local model and request bounded risk analysis."),
                ("Demo Trading","DEMO-only automated execution, preflight, position protection and daily-loss monitoring."),
                ("Risk & settings","Configure your hard risk ceiling and account protection limits."),
                ("Backtesting","Run research backtests on imported historical OHLC data."),
                ("Activity log","Application events, broker messages and diagnostics.")]
        self.page_title.setText(titles[index][0]); self.page_subtitle.setText(titles[index][1])

    def _build_pages(self):
        self.dashboard_page=self.dashboard_tab(); self.markets_page=self.markets_tab(); self.broker_page=self.broker_tab()
        self.data_centre_page=self.data_centre_tab(); self.ollama_page=self.ollama_tab()
        self.demo_trading_page=self.demo_trading_tab()
        self.settings_page=self.settings_tab(); self.backtest_page=self.backtest_tab(); self.journal_page=self.journal_tab()
        for page in (self.dashboard_page,self.markets_page,self.broker_page,self.data_centre_page,
                     self.ollama_page,self.demo_trading_page,self.settings_page,self.backtest_page,self.journal_page):
            self.stack.addWidget(page)

    def _scroll_page(self, content):
        shell=QWidget(); outer=QVBoxLayout(shell); outer.setContentsMargins(0,0,0,0)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame); scroll.setWidget(content); outer.addWidget(scroll)
        return shell

    def _section(self,title,sub=None):
        p=self.panel(); lay=QVBoxLayout(p); lay.setContentsMargins(17,15,17,15); lay.setSpacing(9)
        h=QLabel(title); h.setObjectName("sectionTitle"); lay.addWidget(h)
        if sub:
            s=QLabel(sub); s.setObjectName("muted"); s.setWordWrap(True); lay.addWidget(s)
        return p,lay

    def dashboard_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        metrics=QGridLayout(); metrics.setHorizontalSpacing(11); metrics.setVerticalSpacing(11)
        self.metric_connection=MetricCard("Broker / account","DEMO OFFLINE","cTrader demo authentication")
        self.metric_watch=MetricCard("Markets monitored","04","XAUUSD · EURUSD · GBPUSD · USDJPY")
        self.metric_quotes=MetricCard("Last quote","—","Last price timestamp, not receipt time")
        self.metric_mode=MetricCard("Execution mode","DEMO STOPPED","Orders only after explicit DEMO authorisation and preflight")
        for i,m in enumerate((self.metric_connection,self.metric_watch,self.metric_quotes,self.metric_mode)):
            m.setMinimumHeight(105); metrics.addWidget(m,0,i)
        for i in range(4): metrics.setColumnStretch(i,1)
        l.addLayout(metrics)

        main_row=QHBoxLayout(); main_row.setSpacing(13)
        chart,cl=self._section("HISTORICAL MARKET CHART","OHLC candles from the local database. Dukascopy history is combined with subsequent cTrader live-mid candles; feed source is shown below.")
        chart_head=QHBoxLayout(); chart_head.addWidget(QLabel("INSTRUMENT"))
        self.chart_selector=QComboBox(); self.chart_selector.addItems(WATCHLIST); self.chart_selector.currentTextChanged.connect(self.change_chart_symbol); chart_head.addWidget(self.chart_selector)
        chart_head.addWidget(QLabel("TIMEFRAME"))
        self.chart_tf_selector=QComboBox(); self.chart_tf_selector.addItems(list(SUPPORTED_TIMEFRAMES)); self.chart_tf_selector.setCurrentText("M5"); self.chart_tf_selector.currentTextChanged.connect(lambda _value: self.refresh_price_chart()); chart_head.addWidget(self.chart_tf_selector)
        chart_head.addWidget(QLabel("RANGE"))
        self.chart_range=QComboBox(); self.chart_range.addItems(["Last 100 candles","Last 300 candles","Last 1,000 candles","All available (up to 5,000)"]); self.chart_range.setCurrentIndex(1); self.chart_range.currentIndexChanged.connect(lambda _value: self.refresh_price_chart()); chart_head.addWidget(self.chart_range)
        chart_head.addStretch(); self.pips_label=QLabel("CHANGE IN VIEW  —"); self.pips_label.setObjectName("accent"); chart_head.addWidget(self.pips_label); cl.addLayout(chart_head)
        self.chart_status=QLabel("Download historical OHLC data in Data Centre to populate this chart."); self.chart_status.setObjectName("muted"); self.chart_status.setWordWrap(True); cl.addWidget(self.chart_status)
        self.candle_series=QCandlestickSeries(); self.candle_series.setName("OHLC"); self.candle_series.setIncreasingColor(QColor("#35d49a")); self.candle_series.setDecreasingColor(QColor("#ff6875")); self.candle_series.setBodyWidth(0.65)
        self.price_chart=QChart(); self.price_chart.addSeries(self.candle_series); self.price_chart.legend().hide()
        self.price_chart.setBackgroundBrush(QBrush(QColor("#0b1726"))); self.price_chart.setPlotAreaBackgroundBrush(QBrush(QColor("#0b1726"))); self.price_chart.setPlotAreaBackgroundVisible(True); self.price_chart.setBackgroundRoundness(9); self.price_chart.setMargins(QMargins(10,8,12,8)); self.price_chart.setAnimationOptions(QChart.AnimationOption.NoAnimation); self.price_chart.setTitleBrush(QBrush(QColor("#dce9f8"))); self.price_chart.setTitleFont(QFont("Segoe UI",10,QFont.Weight.DemiBold))
        self.chart_axis_x=QDateTimeAxis(); self.chart_axis_x.setTitleText("UTC"); self.chart_axis_x.setFormat("dd MMM yy"); self.chart_axis_x.setTickCount(6); self.chart_axis_x.setLabelsColor(QColor("#8fa4bd")); self.chart_axis_x.setGridLineColor(QColor("#20364f")); self.chart_axis_x.setLinePenColor(QColor("#344b63"))
        self.chart_axis_y=QValueAxis(); self.chart_axis_y.setTitleText("Price"); self.chart_axis_y.setLabelFormat("%.2f"); self.chart_axis_y.setLabelsColor(QColor("#8fa4bd")); self.chart_axis_y.setGridLineColor(QColor("#20364f")); self.chart_axis_y.setLinePenColor(QColor("#344b63"))
        self.price_chart.addAxis(self.chart_axis_x,Qt.AlignmentFlag.AlignBottom); self.price_chart.addAxis(self.chart_axis_y,Qt.AlignmentFlag.AlignLeft); self.candle_series.attachAxis(self.chart_axis_x); self.candle_series.attachAxis(self.chart_axis_y)
        self.chart_view=QChartView(self.price_chart); self.chart_view.setMinimumHeight(360); self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing); self.chart_view.setFrameShape(QFrame.Shape.NoFrame); self.chart_view.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding); cl.addWidget(self.chart_view)
        chart.setMinimumWidth(650); chart.setMinimumHeight(470); main_row.addWidget(chart,7)

        side=QVBoxLayout(); side.setSpacing(13)
        account,al=self._section("BROKER / ACCOUNT","Authenticated account details only. Financial metrics are not requested by the current read-only build.")
        self.account_id_label=QLabel("Account ID  —"); self.account_id_label.setObjectName("statusText")
        self.account_type_label=QLabel("cTrader DEMO account"); self.account_type_label.setObjectName("positive")
        self.account_data_note=QLabel("Balance, equity, margin and open positions are not loaded. No figures are estimated or fabricated."); self.account_data_note.setObjectName("muted"); self.account_data_note.setWordWrap(True)
        al.addWidget(self.account_id_label); al.addWidget(self.account_type_label); al.addWidget(self.account_data_note); side.addWidget(account,1)

        health,hl=self._section("SYSTEM HEALTH","Broker authentication, market feed, local history and advisory risk are tracked separately.")
        self.engine_status=QLabel("Waiting for cTrader demo connection"); self.engine_status.setObjectName("statusText"); hl.addWidget(self.engine_status)
        self.feed_status=QLabel("Saved prices retain their original timestamps. Initial snapshots are not marked live."); self.feed_status.setObjectName("muted"); self.feed_status.setWordWrap(True); hl.addWidget(self.feed_status)
        self.market_state=QLabel("WAITING FOR MARKET DATA"); self.market_state.setObjectName("warning"); hl.addWidget(self.market_state)
        self.health_broker=QLabel("●  cTrader connection     Not connected"); self.health_broker.setObjectName("warning")
        self.health_feed=QLabel("●  Market data             Waiting"); self.health_feed.setObjectName("warning")
        self.health_storage=QLabel("●  Historical storage       Available"); self.health_storage.setObjectName("positive")
        self.health_execution=QLabel("●  Order execution          Disabled / read only"); self.health_execution.setObjectName("warning")
        self.dashboard_risk_label=QLabel("●  AI risk control           Automatic mode OFF"); self.dashboard_risk_label.setObjectName("warning")
        for item in (self.health_broker,self.health_feed,self.health_storage,self.dashboard_risk_label,self.health_execution): hl.addWidget(item)
        side.addWidget(health,1)
        main_row.addLayout(side,3); l.addLayout(main_row,3)

        lower=QHBoxLayout(); lower.setSpacing(13)
        watch,wl=self._section("MARKET WATCH","Bid, ask, spread and quote age. Initial cTrader snapshots are not counted as live ticks.")
        self.quote_table=self._make_quote_table(); wl.addWidget(self.quote_table); lower.addWidget(watch,7)
        ops,ol=self._section("AI RISK SNAPSHOT","The live advisory multiplier can only reduce your saved user ceiling. It is not connected to order execution.")
        self.dashboard_risk_summary=QLabel("Automatic AI risk monitoring is OFF. Enable it in AI & Ollama to update the advisory factor when a new selected-timeframe candle closes.")
        self.dashboard_risk_summary.setObjectName("muted"); self.dashboard_risk_summary.setWordWrap(True)
        ol.addWidget(self.dashboard_risk_summary)
        self.dashboard_position_note=QLabel("OPEN POSITIONS\nNot queried\n\nPosition and trading history retrieval are not enabled in this read-only release.")
        self.dashboard_position_note.setObjectName("muted"); self.dashboard_position_note.setWordWrap(True); self.dashboard_position_note.setStyleSheet("padding:13px;background:#0b1726;border:1px solid #1c3047;border-radius:9px")
        ol.addWidget(self.dashboard_position_note); lower.addWidget(ops,3); l.addLayout(lower,1)

        coverage,cvl=self._section("HISTORICAL DATA COVERAGE","Actual candle counts and date ranges stored locally for the selected dashboard timeframe.")
        self.dashboard_coverage_table=QTableWidget(0,5); self.dashboard_coverage_table.setHorizontalHeaderLabels(["SYMBOL","CANDLES","FIRST BAR (UTC)","LAST BAR (UTC)","SOURCES"])
        self.dashboard_coverage_table.verticalHeader().setVisible(False); self.dashboard_coverage_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.dashboard_coverage_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); self.dashboard_coverage_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.dashboard_coverage_table.setFixedHeight(175)
        cvl.addWidget(self.dashboard_coverage_table); l.addWidget(coverage)
        self.refresh_dashboard_coverage(); self.refresh_price_chart()
        return self._scroll_page(w)

    def _make_quote_table(self):
        table=QTableWidget(4,7); table.setHorizontalHeaderLabels(["INSTRUMENT","BID","ASK","SPREAD","MID","QUOTE AGE","SOURCE"])
        table.verticalHeader().setVisible(False); table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); table.setAlternatingRowColors(True); table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); table.setMinimumHeight(190); table.setFixedHeight(205)
        self.quote_cells={}
        for row,sym in enumerate(WATCHLIST):
            vals=[sym,"—","—","—","—","No quote","—"]
            for col,val in enumerate(vals):
                item=QTableWidgetItem(val)
                item.setTextAlignment((Qt.AlignmentFlag.AlignLeft if col in (0,6) else Qt.AlignmentFlag.AlignRight)|Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row,col,item)
            self.quote_cells[sym]=[table.item(row,c) for c in range(1,7)]
        return table

    def markets_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("MARKET WATCH","The first cTrader spot event after subscribing is a snapshot and may contain the closing price when the market is closed. Subsequent events are treated as price updates.")
        self.market_table=QTableWidget(4,7); self.market_table.setHorizontalHeaderLabels(["INSTRUMENT","BID","ASK","SPREAD","MID","QUOTE AGE","SOURCE"])
        self.market_table.verticalHeader().setVisible(False); self.market_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.market_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); self.market_table.setAlternatingRowColors(True); self.market_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.market_table.setFixedHeight(230)
        self.market_cells={}
        for row,sym in enumerate(WATCHLIST):
            for col,val in enumerate([sym,"—","—","—","—","No quote","—"]): self.market_table.setItem(row,col,QTableWidgetItem(val))
            self.market_cells[sym]=[self.market_table.item(row,c) for c in range(1,7)]
        pl.addWidget(self.market_table); l.addWidget(p)
        detail,dl=self._section("DATA INTEGRITY","All stored quotes retain their original cTrader timestamp. When the market is closed the app keeps the last prices visible, marks them as snapshots and does not animate them as live data.")
        self.markets_detail=QLabel("Last-known prices are retained locally in the quote database."); self.markets_detail.setObjectName("muted"); self.markets_detail.setWordWrap(True); dl.addWidget(self.markets_detail); l.addWidget(detail); l.addStretch()
        return self._scroll_page(w)

    def restore_quotes(self):
        try:
            for sym in WATCHLIST:
                rows=self.store.recent_quotes(sym,limit=600)
                self.price_points[sym]=[float(row[1]) for row in rows if row[1] is not None]
                latest=self.store.latest_quote(sym)
                if latest:
                    stamp,bid,ask=latest; self.latest_quote_stamp[sym]=stamp
                    self.quote_meta[sym]={"stamp":stamp,"event_kind":"saved","source":"LOCAL SAVE"}
                    self._set_quote_values(sym,bid,ask,stamp,"LOCAL SAVE")
            self.refresh_price_chart(); self.refresh_feed_state()
        except Exception as exc: self.log("WARNING","DATA",f"Could not restore quote history: {exc}")

    def _set_quote_values(self,symbol,bid,ask,stamp,source):
        fmt=lambda x: "—" if x is None else (f"{x:.2f}" if symbol=="XAUUSD" else (f"{x:.3f}" if symbol=="USDJPY" else f"{x:.5f}"))
        spread=(ask-bid) if bid is not None and ask is not None else None
        mid=(ask+bid)/2 if bid is not None and ask is not None else (bid if bid is not None else ask)
        age=self._quote_age(stamp) if stamp else "Unknown"
        values=[fmt(bid),fmt(ask),fmt(spread),fmt(mid),age,source]
        if hasattr(self,"quote_cells") and symbol in self.quote_cells:
            for item,val in zip(self.quote_cells[symbol],values): item.setText(val)
        if hasattr(self,"market_cells") and symbol in self.market_cells:
            for item,val in zip(self.market_cells[symbol],values): item.setText(val)

    @staticmethod
    def _quote_age(stamp):
        try: return quote_age_label(stamp)
        except Exception: return "Unknown"

    def refresh_feed_state(self):
        now_mono=time.monotonic(); now_utc=datetime.now(timezone.utc)
        live=[]
        for symbol, received in self.last_market_update_received.items():
            if not self.connected or now_mono-received >= 90:
                continue
            meta=self.quote_meta.get(symbol,{})
            if not meta.get("timestamp_verified"):
                continue
            try:
                source_dt=datetime.fromisoformat(meta["stamp"].replace("Z","+00:00"))
                if source_dt.tzinfo is None: source_dt=source_dt.replace(tzinfo=timezone.utc)
                source_age=max(0.0,(now_utc-source_dt.astimezone(timezone.utc)).total_seconds())
                if source_age < 90: live.append(symbol)
            except (KeyError,TypeError,ValueError):
                continue
        saved=[symbol for symbol in WATCHLIST if symbol in self.latest_quote_stamp]
        label=market_feed_label(bool(live),bool(saved),now_utc,connected=self.connected)
        self.market_state.setText(label) if hasattr(self,"market_state") else None
        if hasattr(self,"market_state"):
            self.market_state.setObjectName("positive" if live else "warning")
            self.market_state.style().unpolish(self.market_state); self.market_state.style().polish(self.market_state)
        if live:
            text="Live price updates received for: "+", ".join(sorted(live))+". Prices are time-stamped at source."
            color="positive"; feed_short="Live price updates"
        elif self.connected and saved and (now_utc.weekday()==5 or (now_utc.weekday()==6 and now_utc.hour<22) or (now_utc.weekday()==4 and now_utc.hour>=22)):
            text="cTrader delivered the initial spot snapshots. Markets are closed for the weekend; these are last-session prices, not live ticks."
            color="warning"; feed_short="Market closed · last session prices"
        elif self.connected and saved:
            text="Initial spot snapshots loaded. Waiting for a subsequent server-side price update before labelling any quote live."
            color="warning"; feed_short="Connected · awaiting next price update"
        elif saved:
            newest=max(self.latest_quote_stamp.values())
            text=f"Disconnected or idle. Showing last-known prices; latest stored timestamp: {newest.replace('T',' ')[:19]} UTC."
            color="warning"; feed_short="Last-known prices"
        else:
            text="No market quotes have been received or saved yet."
            color="warning"; feed_short="Waiting for first quote"
        if hasattr(self,"feed_status"):
            self.feed_status.setText(text); self.feed_status.setObjectName("muted"); self.feed_status.style().unpolish(self.feed_status); self.feed_status.style().polish(self.feed_status)
        if hasattr(self,"market_state"):
            self.market_state.setText(label)
        if saved:
            newest=max(self.latest_quote_stamp.values())
            if live:
                update_stamps=[self.latest_quote_stamp.get(x) for x in live if self.latest_quote_stamp.get(x)]
                stamp=max(update_stamps) if update_stamps else newest
                self.metric_quotes.set_value(stamp[11:19]+" UTC" if len(stamp)>=19 else self._quote_age(stamp))
                self.metric_quotes.set_hint("Most recent source timestamp for a price update")
            else:
                self.metric_quotes.set_value(self._quote_age(newest))
                self.metric_quotes.set_hint("Age of the most recent known quote")
        else:
            self.metric_quotes.set_value("—"); self.metric_quotes.set_hint("No quote received yet")
        if hasattr(self,"health_broker"):
            self.health_broker.setText("●  cTrader connection     "+("Authenticated" if self.connected else "Disconnected"))
            self.health_broker.setObjectName("positive" if self.connected else "warning")
            self.health_feed.setText("●  Market data             "+feed_short)
            self.health_feed.setObjectName("positive" if live else "warning")
            self.health_execution.setText(self._execution_health_text())
            for lab in (self.health_broker,self.health_feed,self.health_execution):
                lab.style().unpolish(lab); lab.style().polish(lab)
        for symbol, meta in self.quote_meta.items():
            age = self._quote_age(meta.get("stamp"))
            for mapping in (getattr(self,"quote_cells",{}), getattr(self,"market_cells",{})):
                cells = mapping.get(symbol)
                if cells and len(cells) >= 5:
                    cells[4].setText(age)
        if hasattr(self,"footer_status"):
            self.footer_status.setText(("cTrader demo authenticated" if self.connected else "Not connected")+"  •  "+feed_short)
            self.footer_dot.setObjectName("positive" if live else ("warning" if self.connected else "negative"))
            self.footer_dot.style().unpolish(self.footer_dot); self.footer_dot.style().polish(self.footer_dot)
        if hasattr(self,"risk_preview"):
            self.refresh_dynamic_risk_display()

    def broker_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("cTRADER OPEN API","Connect to the cTrader DEMO environment only. This build requests trading permission because it can submit demo orders after explicit preflight and consent.")
        form=QFormLayout(); self.client_id=QLineEdit(); self.client_id.setPlaceholderText("cTrader Open API Client ID")
        self.client_secret=QLineEdit(); self.client_secret.setEchoMode(QLineEdit.EchoMode.Password); self.client_secret.setPlaceholderText("cTrader Open API Client Secret")
        try:
            saved_id=keyring.get_password("MT5AutoTrader","ctrader_client_id"); saved_secret=keyring.get_password("MT5AutoTrader","ctrader_client_secret")
            if saved_id:self.client_id.setText(saved_id)
            if saved_secret:self.client_secret.setText(saved_secret)
        except Exception:pass
        form.addRow("Client ID",self.client_id); form.addRow("Client Secret",self.client_secret); pl.addLayout(form)
        uri=QLabel("Redirect URI:  http://127.0.0.1:8765/callback"); uri.setObjectName("accent"); uri.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); pl.addWidget(uri)
        self.connect_btn=QPushButton("AUTHORISE cTRADER DEMO ACCOUNT"); self.connect_btn.setObjectName("primary"); self.connect_btn.clicked.connect(self.connect_ctrader); pl.addWidget(self.connect_btn)
        self.broker_status=QLabel("Not connected. DEMO execution is unavailable until the account is authorised with trading permission."); self.broker_status.setWordWrap(True); self.broker_status.setObjectName("muted"); pl.addWidget(self.broker_status); l.addWidget(p)
        sec,sl=self._section("SECURITY & PERMISSIONS","Credentials and OAuth tokens are stored in Windows Credential Manager. The Client Secret is never written to the app database or backup.")
        permission_note=QLabel("OAuth scope: trading. The connector uses the cTrader DEMO endpoint and filters out LIVE accounts. Order submission is additionally gated by broker FULL_ACCESS, a safety preflight, a per-session confirmation and hard risk limits. This build contains no LIVE-account execution path. Re-authorise once after installing this version so the token includes trading permission.")
        permission_note.setWordWrap(True); permission_note.setObjectName("warning"); sl.addWidget(permission_note); l.addWidget(sec); l.addStretch()
        return self._scroll_page(w)

    def data_centre_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        intro,il=self._section("HISTORICAL DATA CENTRE","Historical research candles are sourced independently from Dukascopy. cTrader remains your demo account and live-price connection.")
        source_note=QLabel("SOURCE: DUKASCOPY PUBLIC HISTORICAL FEED  •  BID + ASK ARCHIVE  •  MIDPOINT OHLC IMPORTED FOR CHARTS / AI  •  UTC")
        source_note.setObjectName("accent"); source_note.setWordWrap(True); il.addWidget(source_note)
        form=QFormLayout()
        self.history_symbol=QComboBox(); self.history_symbol.addItems([*WATCHLIST,"All four instruments"])
        self.history_timeframe=QComboBox(); self.history_timeframe.addItems(list(SUPPORTED_TIMEFRAMES)); self.history_timeframe.setCurrentText("M5")
        self.history_years=QComboBox(); self.history_years.addItems(["1 year","2 years","3 years","4 years","5 years"]); self.history_years.setCurrentIndex(4)
        form.addRow("Instrument",self.history_symbol); form.addRow("Timeframe",self.history_timeframe); form.addRow("History target",self.history_years)
        il.addLayout(form)
        buttons=QHBoxLayout()
        self.history_start_btn=QPushButton("Download / resume history"); self.history_start_btn.setObjectName("primary"); self.history_start_btn.clicked.connect(self.start_history_download); self.history_start_btn.setEnabled(True)
        self.history_cancel_btn=QPushButton("Pause download"); self.history_cancel_btn.clicked.connect(self.cancel_history_download); self.history_cancel_btn.setEnabled(False)
        refresh=QPushButton("Refresh local coverage"); refresh.clicked.connect(self.refresh_history_coverage)
        buttons.addWidget(self.history_start_btn); buttons.addWidget(self.history_cancel_btn); buttons.addWidget(refresh); il.addLayout(buttons)
        self.history_progress=QProgressBar(); self.history_progress.setRange(0,100); self.history_progress.setValue(0); self.history_progress.setFormat("Idle"); il.addWidget(self.history_progress)
        self.history_status=QLabel("Ready. Historical downloads do not require a cTrader login.")
        self.history_status.setObjectName("muted"); self.history_status.setWordWrap(True); il.addWidget(self.history_status)
        note=QLabel("Dukascopy has published M1 history for these instruments back to May 2003. M5/M15/H4 are resampled from stored source candles. Five-year coverage is the target, not a guarantee; actual rows are counted and gaps are not fabricated. The feed is independent of your broker and can differ from cTrader execution prices/spreads.")
        note.setObjectName("warning"); note.setWordWrap(True); il.addWidget(note); l.addWidget(intro)

        coverage,cl=self._section("LOCAL OHLC COVERAGE","Historical data and its BID/ASK Parquet source archive stay on this PC. They are not uploaded to GitHub.")
        self.history_table=QTableWidget(0,6); self.history_table.setHorizontalHeaderLabels(["SYMBOL","TIMEFRAME","SOURCE","CANDLES","FIRST BAR (UTC)","LAST BAR (UTC)"])
        self.history_table.verticalHeader().setVisible(False); self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.history_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.history_table.setMinimumHeight(240)
        cl.addWidget(self.history_table); l.addWidget(coverage,1)
        self.refresh_history_coverage()
        return self._scroll_page(w)

    def refresh_history_coverage(self):
        if not hasattr(self,"history_table"): return
        rows=self.store.candle_stats()
        self.history_table.setRowCount(len(rows))
        def date_label(ms):
            try:return datetime.fromtimestamp(int(ms)/1000,timezone.utc).strftime("%Y-%m-%d %H:%M")
            except Exception:return "—"
        for row,record in enumerate(rows):
            symbol,timeframe,source,count,first,last=record
            values=[symbol,timeframe,source,f"{count:,}",date_label(first),date_label(last)]
            for col,value in enumerate(values): self.history_table.setItem(row,col,QTableWidgetItem(str(value)))

    def start_history_download(self):
        if self.history_worker and self.history_worker.isRunning():
            QMessageBox.information(self,"Download running","A historical download is already running."); return
        choice=self.history_symbol.currentText()
        symbols=list(WATCHLIST) if choice=="All four instruments" else [choice]
        timeframe=self.history_timeframe.currentText()
        years=self.history_years.currentIndex()+1
        base_hint={"M1":"M1","M5":"M1 → M5","M15":"M1 → M15","H1":"H1","H4":"H1 → H4","D1":"D1"}.get(timeframe,timeframe)
        answer=QMessageBox.question(self,"Download independent historical OHLC data",
            f"Download up to {years} year(s) of {timeframe} candles for {', '.join(symbols)}?\n\n"
            f"Source: Dukascopy independent historical feed ({base_hint}). The downloader keeps resumable BID and ASK source files locally, then imports midpoint candles for charts and AI.\n\n"
            "These historical prices are not your broker's exact execution feed. No orders will be placed.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return
        self.history_worker=DukascopyHistoryWorker(self.store,symbols,timeframe,years,self)
        self.history_worker.progress.connect(self.on_history_progress)
        self.history_worker.completed.connect(self.on_history_completed)
        self.history_worker.failed.connect(self.on_history_failed)
        self.history_worker.finished.connect(lambda:self.history_cancel_btn.setEnabled(False))
        self.history_start_btn.setEnabled(False); self.history_cancel_btn.setEnabled(True)
        self.history_progress.setRange(0,0); self.history_progress.setFormat("Downloading Dukascopy history…")
        self.history_status.setText("Connecting to the independent historical-data feed…")
        self.history_worker.start()

    def cancel_history_download(self):
        if self.history_worker and self.history_worker.isRunning():
            self.history_worker.cancel(); self.history_status.setText("Pause requested. Current response will be saved before stopping…")
            self.history_cancel_btn.setEnabled(False)

    def on_history_progress(self,message,saved_count,symbol_count):
        if symbol_count and symbol_count > 0:
            self.history_progress.setRange(0, int(symbol_count))
            self.history_progress.setValue(max(0, min(int(saved_count), int(symbol_count))))
        self.history_status.setText(message)

    def on_history_completed(self,result):
        self.history_progress.setRange(0,100); self.history_progress.setValue(0 if result.get("cancelled") else 100)
        self.history_progress.setFormat("Paused — resume available" if result.get("cancelled") else "Download pass complete")
        self.history_start_btn.setEnabled(True)
        summary=f"Imported {result.get('saved_this_run',0):,} {result.get('source','historical')} candles. Completed: {', '.join(result.get('symbols_completed',[])) or 'none'}."
        if result.get("cancelled"):
            summary += " Download paused; run again to resume from completed source chunks."
        if result.get("warnings"):
            summary += " Warnings: " + " | ".join(result["warnings"][:3])
        self.history_status.setText(summary)
        self.refresh_history_coverage(); self.refresh_dashboard_coverage(); self.refresh_price_chart(); self.log("INFO","HISTORY",self.history_status.text())

    def on_history_failed(self,message):
        self.history_progress.setRange(0,100); self.history_progress.setValue(0); self.history_progress.setFormat("Download stopped with error")
        self.history_start_btn.setEnabled(True); self.history_cancel_btn.setEnabled(False)
        self.history_status.setText("Historical download failed: "+message); self.log("ERROR","HISTORY",message)

    def ollama_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        panel,pl=self._section("LOCAL OLLAMA ENGINE","Connects to the Ollama server on this PC only (127.0.0.1:11434). Prompts and historical features are not sent to a cloud AI service.")
        self.ollama_status_label=QLabel("●  NOT CONNECTED"); self.ollama_status_label.setObjectName("warning"); self.ollama_status_label.setStyleSheet("font-size:15pt;font-weight:750")
        self.ollama_version_label=QLabel("Installed version: not detected"); self.ollama_version_label.setObjectName("muted")
        self.ollama_model_count=QLabel("Installed models: not detected"); self.ollama_model_count.setObjectName("muted")
        pl.addWidget(self.ollama_status_label); pl.addWidget(self.ollama_version_label); pl.addWidget(self.ollama_model_count)
        top=QHBoxLayout()
        self.ollama_connect_btn=QPushButton("Connect / refresh Ollama"); self.ollama_connect_btn.setObjectName("primary"); self.ollama_connect_btn.clicked.connect(lambda:self.run_ollama_task("status"))
        self.ollama_latest_btn=QPushButton("Check latest Ollama version"); self.ollama_latest_btn.clicked.connect(lambda:self.run_ollama_task("latest"))
        self.ollama_download_btn=QPushButton("Download Ollama installer"); self.ollama_download_btn.clicked.connect(lambda:self.run_ollama_task("download_installer"))
        top.addWidget(self.ollama_connect_btn); top.addWidget(self.ollama_latest_btn); top.addWidget(self.ollama_download_btn); pl.addLayout(top)
        model_form=QFormLayout(); self.ollama_model=QComboBox(); self.ollama_model.setEditable(True); self.ollama_model.addItem("qwen3.5:4b"); self.ollama_model.setCurrentText(self.settings.value("ollama_model","qwen3.5:4b"))
        self.ollama_model.setToolTip("Choose a locally installed model, or type a model tag to download it.")
        model_form.addRow("Active local model",self.ollama_model); pl.addLayout(model_form)
        model_buttons=QHBoxLayout()
        self.ollama_pull_btn=QPushButton("Download selected model"); self.ollama_pull_btn.clicked.connect(self.pull_ollama_model)
        self.ollama_test_btn=QPushButton("Test local AI"); self.ollama_test_btn.clicked.connect(self.test_ollama_model)
        model_buttons.addWidget(self.ollama_pull_btn); model_buttons.addWidget(self.ollama_test_btn); pl.addLayout(model_buttons)
        self.ollama_progress=QProgressBar(); self.ollama_progress.setRange(0,100); self.ollama_progress.setValue(0); self.ollama_progress.setFormat("Idle")
        self.ollama_log=QPlainTextEdit(); self.ollama_log.setReadOnly(True); self.ollama_log.setMaximumHeight(120); self.ollama_log.setPlaceholderText("Ollama connection, model download and test messages appear here.")
        pl.addWidget(self.ollama_progress); pl.addWidget(self.ollama_log); l.addWidget(panel)

        risk,rpl=self._section("AI RISK REVIEW","The local model reviews calculated OHLC features and may only reduce your user-selected risk ceiling. It cannot place, amend or close trades.")
        rf=QFormLayout(); self.ai_symbol=QComboBox(); self.ai_symbol.addItems(WATCHLIST); self.ai_timeframe=QComboBox(); self.ai_timeframe.addItems(list(SUPPORTED_TIMEFRAMES)); self.ai_timeframe.setCurrentText("M5")
        rf.addRow("Instrument",self.ai_symbol); rf.addRow("Historical timeframe",self.ai_timeframe); rpl.addLayout(rf)
        self.ai_review_btn=QPushButton("Run AI risk review on saved history"); self.ai_review_btn.setObjectName("primary"); self.ai_review_btn.clicked.connect(self.run_ai_risk_review); rpl.addWidget(self.ai_review_btn)
        self.auto_risk_toggle=QCheckBox("Enable automatic AI risk-factor updates")
        self.auto_risk_toggle.setToolTip("When enabled, Ollama is asked to reassess risk after each newly completed cTrader candle for the selected instrument and timeframe.")
        self.auto_risk_toggle.setChecked(False)
        self.auto_risk_toggle.toggled.connect(self.set_auto_risk_enabled)
        rpl.addWidget(self.auto_risk_toggle)
        self.auto_risk_status_label=QLabel("OFF — manual risk ceiling only. Auto mode is opt-in each time the application starts.")
        self.auto_risk_status_label.setObjectName("warning"); self.auto_risk_status_label.setWordWrap(True); rpl.addWidget(self.auto_risk_status_label)
        self.ai_risk_result=QLabel("AI risk review not run. Download historical OHLC candles first; at least 60 are required. Fewer than 1,000 candles are treated as limited data and cap the advisory risk multiplier at 0.50.")
        self.ai_risk_result.setObjectName("muted"); self.ai_risk_result.setWordWrap(True); rpl.addWidget(self.ai_risk_result); l.addWidget(risk)
        warning=QLabel("Research/advisory only: Ollama is not trained by these candle downloads. Automatic mode runs only after a new completed, timestamped cTrader candle for the selected symbol/timeframe; when the market is closed or no fresh candle arrives, it waits. Risk reductions apply immediately, increases are gradual, stale/failed assessments block the advisory factor, and the user ceiling remains absolute. This build does not submit or manage orders. A separate supervised ML model, transaction-cost-aware backtests and out-of-sample validation are required before any execution control is trusted.")
        warning.setObjectName("warning"); warning.setWordWrap(True); l.addWidget(warning); l.addStretch()
        return self._scroll_page(w)

    def run_ollama_task(self,task,model=None,symbol="XAUUSD",timeframe="M5",automatic=False):
        if self.ollama_worker and self.ollama_worker.isRunning():
            if automatic:
                self.pending_auto_risk=(symbol,timeframe)
                return
            QMessageBox.information(self,"AI task running","Wait for the current Ollama operation to finish."); return
        model=model if model is not None else (self.ollama_model.currentText().strip() if hasattr(self,"ollama_model") else "")
        self.ollama_task_automatic=bool(automatic)
        self.ollama_worker=OllamaWorker(task,model,store=self.store,symbol=symbol,timeframe=timeframe,
                                        risk_ceiling=(self.risk_slider.value()*.05 if hasattr(self,"risk_slider") else .25),
                                        automatic=automatic,parent=self)
        self.ollama_worker.progress.connect(self.on_ollama_progress); self.ollama_worker.succeeded.connect(self.on_ollama_success); self.ollama_worker.failed.connect(self.on_ollama_failed)
        self.ollama_worker.finished.connect(self.on_ollama_worker_finished)
        if hasattr(self,"ollama_progress"):
            self.ollama_progress.setRange(0,0); self.ollama_progress.setFormat("Working…")
        if automatic and hasattr(self,"auto_risk_status_label"):
            self.auto_risk_status_label.setText(f"ASSESSING — {symbol} {timeframe} completed candle using local Ollama.")
        self.ollama_worker.start()

    def on_ollama_worker_finished(self):
        self.ollama_task_automatic=False
        pending=self.pending_auto_risk
        self.pending_auto_risk=None
        if pending and self.auto_risk_enabled:
            symbol,timeframe=pending
            QTimer.singleShot(350,lambda:self.run_ollama_task("risk",symbol=symbol,timeframe=timeframe,automatic=True))

    def on_ollama_progress(self,message):
        if hasattr(self,"ollama_log"): self.ollama_log.appendPlainText(message)
        if hasattr(self,"ollama_progress"): self.ollama_progress.setFormat(message[:90])

    def on_ollama_success(self,result):
        if hasattr(self,"ollama_progress"):
            self.ollama_progress.setRange(0,100); self.ollama_progress.setValue(100); self.ollama_progress.setFormat("Complete")
        if result.get("connected"):
            self.ollama_connected=True; self.ollama_version=result.get("version","unknown"); self.ollama_models=result.get("models",[])
            self.ollama_status_label.setText("●  OLLAMA CONNECTED · LOCAL ONLY"); self.ollama_status_label.setObjectName("positive")
            self.ollama_version_label.setText("Installed version: "+self.ollama_version)
            self.ollama_model_count.setText(f"Installed models: {len(self.ollama_models)}")
            selected=self.ollama_model.currentText().strip()
            self.ollama_model.clear(); self.ollama_model.addItems(self.ollama_models or ["qwen3.5:4b"]); self.ollama_model.setCurrentText(selected or (self.ollama_models[0] if self.ollama_models else "qwen3.5:4b"))
            self.ollama_log.appendPlainText(f"Connected to local Ollama v{self.ollama_version}. Models: {', '.join(self.ollama_models) or 'none installed'}")
            self.log("INFO","OLLAMA",f"Local Ollama connected, version {self.ollama_version}, models={len(self.ollama_models)}")
        elif result.get("task")=="test":
            self.ollama_log.appendPlainText("AI test successful: "+result["response"])
        elif result.get("task")=="download_installer":
            path=result["path"]; self.ollama_log.appendPlainText("Official installer downloaded: "+path)
            QMessageBox.information(self,"Ollama installer downloaded",f"The official Ollama Windows installer has been downloaded to:\n{path}\n\nClose Ollama before running the installer. The installer has not been launched automatically.")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        elif "risk" in result.get("task", "") or "assessment" in result:
            assessment=result["assessment"]
            if result.get("automatic") and self.auto_risk_enabled:
                try:
                    self.dynamic_risk.set_ceiling(self.risk_slider.value()*.05)
                    applied=self.dynamic_risk.apply_assessment(assessment,result["timeframe"],result["assessed_at_ms"])
                    self.auto_risk_status_label.setText(
                        f"AUTO ACTIVE — {result['symbol']} {result['timeframe']} · multiplier {self.dynamic_risk.multiplier:.2f} · effective advisory risk {applied:.3f}%")
                    self.auto_risk_status_label.setObjectName("positive")
                    self.refresh_dynamic_risk_display()
                except Exception as exc:
                    self.dynamic_risk.invalidate(f"Risk controller rejected assessment: {exc}")
                    self.refresh_dynamic_risk_display()
                    self.log("ERROR","AI RISK",str(exc))
            self.ai_risk_result.setText(
                f"AI assessment for {result['symbol']} {result['timeframe']}\n"
                f"Regime: {assessment['market_regime'].replace('_',' ').upper()}  •  Data quality: {assessment['data_quality'].upper()}\n"
                f"Model risk multiplier: {assessment['risk_multiplier']:.2f}  •  User ceiling: {result['ceiling_pct']:.2f}%  •  Worker estimate: {result['effective_risk_pct']:.3f}%\n"
                f"Reason: {assessment['risk_note']}\n"
                + ("Automatically applied to the runtime advisory risk factor. " if result.get("automatic") else "Manual advisory only. ")
                + "It does not control or submit broker orders.")
            self.log("INFO","AI RISK",self.ai_risk_result.text().replace("\n"," | "))
        elif "version" in result and "html_url" in result:
            latest=result["version"]; self.ollama_log.appendPlainText(f"Latest stable Ollama release: {latest}. Release notes: {result['html_url']}")
            if self.ollama_connected and latest and self.ollama_version != latest:
                answer=QMessageBox.question(self,"Ollama update available",f"Latest stable Ollama is {latest}; locally installed version is {self.ollama_version}.\n\nDownload the official Windows installer?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
                if answer==QMessageBox.StandardButton.Yes: self.run_ollama_task("download_installer")
        elif "model" in result and result.get("status")=="downloaded":
            self.ollama_log.appendPlainText(f"Model {result['model']} downloaded successfully.")
            # The worker may still be winding down when this signal is handled.
            QTimer.singleShot(500, lambda: self.run_ollama_task("status"))
        else:
            self.ollama_log.appendPlainText(str(result))

    def on_ollama_failed(self,message):
        if self.ollama_task_automatic and self.auto_risk_enabled:
            self.dynamic_risk.invalidate("Automatic assessment failed: " + str(message))
            self.refresh_dynamic_risk_display()
            if hasattr(self,"auto_risk_toggle"):
                self.auto_risk_toggle.blockSignals(True); self.auto_risk_toggle.setChecked(False); self.auto_risk_toggle.blockSignals(False)
            self.auto_risk_enabled=False; self.pending_auto_risk=None
            if hasattr(self,"auto_risk_status_label"):
                self.auto_risk_status_label.setText("AUTO PAUSED — assessment failed; advisory risk blocked. Check Ollama and historical data, then re-enable.")
                self.auto_risk_status_label.setObjectName("warning")
        if hasattr(self,"ollama_progress"):
            self.ollama_progress.setRange(0,100); self.ollama_progress.setValue(0); self.ollama_progress.setFormat("Failed")
        if hasattr(self,"ollama_log"): self.ollama_log.appendPlainText("ERROR: "+message)
        if hasattr(self,"ollama_status_label") and not self.ollama_connected:
            self.ollama_status_label.setText("●  OLLAMA NOT CONNECTED"); self.ollama_status_label.setObjectName("warning")
        self.log("ERROR","OLLAMA",message)

    def pull_ollama_model(self):
        model=self.ollama_model.currentText().strip()
        if not model: QMessageBox.warning(self,"Model required","Enter a model tag such as qwen3.5:4b."); return
        self.settings.setValue("ollama_model",model); self.run_ollama_task("pull",model)

    def test_ollama_model(self):
        model=self.ollama_model.currentText().strip()
        if not model: QMessageBox.warning(self,"Model required","Select or enter an installed model."); return
        self.run_ollama_task("test",model)

    def run_ai_risk_review(self):
        model=self.ollama_model.currentText().strip()
        if not self.ollama_connected:
            QMessageBox.warning(self,"Ollama unavailable","Connect to the local Ollama server first."); return
        if not model or model not in self.ollama_models:
            QMessageBox.warning(self,"Model unavailable","Select a model shown in the installed-model list, or download it first."); return
        self.run_ollama_task("risk",model,symbol=self.ai_symbol.currentText(),timeframe=self.ai_timeframe.currentText())

    def set_auto_risk_enabled(self, enabled):
        if enabled:
            model=self.ollama_model.currentText().strip() if hasattr(self,"ollama_model") else ""
            if not self.ollama_connected or not model or model not in self.ollama_models:
                self.auto_risk_toggle.blockSignals(True); self.auto_risk_toggle.setChecked(False); self.auto_risk_toggle.blockSignals(False)
                QMessageBox.warning(self,"Local AI unavailable","Connect Ollama and select an installed model before enabling automatic risk updates.")
                return
            self.auto_risk_enabled=True
            sym=self.ai_symbol.currentText(); tf=self.ai_timeframe.currentText()
            text=f"ARMED — waiting for the next completed, timestamped cTrader {tf} candle for {sym}. No repeated calls while the market is closed."
            self.auto_risk_status_label.setText(text); self.auto_risk_status_label.setObjectName("warning")
            self.log("INFO","AI RISK",f"Automatic advisory risk updates enabled for {sym} {tf}; trigger is a newly completed cTrader candle.")
        else:
            self.auto_risk_enabled=False; self.pending_auto_risk=None
            self.auto_risk_status_label.setText("OFF — manual risk ceiling only. No AI factor is being applied.")
            self.auto_risk_status_label.setObjectName("warning")
            self.log("INFO","AI RISK","Automatic advisory risk updates disabled by user.")
        self.refresh_dynamic_risk_display()

    def _auto_risk_candle_closed(self, symbol, timeframe, candle_time_ms):
        if not self.auto_risk_enabled:
            return
        if symbol != self.ai_symbol.currentText() or timeframe != self.ai_timeframe.currentText():
            return
        key=(symbol,timeframe)
        if self.auto_risk_last_candle.get(key)==int(candle_time_ms):
            return
        self.auto_risk_last_candle[key]=int(candle_time_ms)
        model=self.ollama_model.currentText().strip()
        if not self.ollama_connected or model not in self.ollama_models:
            self.dynamic_risk.invalidate("Ollama is unavailable; automatic risk is blocked.")
            self.refresh_dynamic_risk_display()
            self.auto_risk_status_label.setText("PAUSED — local Ollama is not available. Reconnect it and re-enable auto mode.")
            self.auto_risk_toggle.setChecked(False)
            return
        self.run_ollama_task("risk",model,symbol=symbol,timeframe=timeframe,automatic=True)

    def refresh_dynamic_risk_display(self):
        if not hasattr(self,"risk_preview") or not hasattr(self,"risk_slider"):
            return
        ceiling=self.risk_slider.value()*.05
        try:self.dynamic_risk.set_ceiling(ceiling)
        except ValueError:pass
        now_ms=int(time.time()*1000)
        if self.auto_risk_enabled:
            effective=self.dynamic_risk.effective_risk_pct(now_ms=now_ms)
            multiplier="—" if self.dynamic_risk.multiplier is None else f"{self.dynamic_risk.multiplier:.2f}"
            status=self.dynamic_risk.status(now_ms)
            self.risk_preview.setText(f"MAXIMUM {ceiling:.2f}%  •  AI MULTIPLIER {multiplier}  •  EFFECTIVE {effective:.3f}%")
            self.risk_hint.setText(f"{status}. {self.dynamic_risk.reason} Risk increases are limited to +0.15 multiplier per new candle; reductions apply immediately. No broker orders are active.")
            if hasattr(self,"dashboard_risk_label"):
                self.dashboard_risk_label.setText(f"●  AI risk control           {status} · {effective:.3f}%")
                self.dashboard_risk_label.setObjectName("positive" if "ACTIVE" in status else "warning")
            if hasattr(self,"dashboard_risk_summary"):
                self.dashboard_risk_summary.setText(f"Auto AI risk is ON for {self.ai_symbol.currentText()} {self.ai_timeframe.currentText()}. Current effective advisory risk: {effective:.3f}% against a {ceiling:.2f}% user ceiling. {status}.")
        else:
            self.risk_preview.setText(f"MAXIMUM RISK {ceiling:.2f}%  •  AI AUTO RISK OFF")
            self.risk_hint.setText("The user-selected ceiling is saved and can be changed immediately. No AI multiplier is being applied while automatic mode is off.")
            if hasattr(self,"dashboard_risk_label"):
                self.dashboard_risk_label.setText("●  AI risk control           Automatic mode OFF")
                self.dashboard_risk_label.setObjectName("warning")
            if hasattr(self,"dashboard_risk_summary"):
                self.dashboard_risk_summary.setText("Automatic AI risk monitoring is OFF. Enable it in AI & Ollama to update the advisory factor after a new completed cTrader candle.")
        if hasattr(self,"dashboard_risk_label"):
            self.dashboard_risk_label.style().unpolish(self.dashboard_risk_label); self.dashboard_risk_label.style().polish(self.dashboard_risk_label)

    def demo_trading_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        intro,il=self._section("DEMO AUTOMATED TRADING", "This page can submit and manage orders on a cTrader DEMO account only. It has no LIVE-account execution path. Nothing is submitted until you pass preflight, tick the consent box and confirm START DEMO BOT.")
        self.demo_trading_status=QLabel("●  BOT STOPPED — no orders are being submitted")
        self.demo_trading_status.setObjectName("warning"); self.demo_trading_status.setWordWrap(True)
        self.demo_account_summary=QLabel("cTrader DEMO account not yet verified.")
        self.demo_account_summary.setObjectName("muted"); self.demo_account_summary.setWordWrap(True)
        il.addWidget(self.demo_trading_status); il.addWidget(self.demo_account_summary)
        controls=QHBoxLayout()
        self.demo_preflight_btn=QPushButton("RUN SAFETY PREFLIGHT"); self.demo_preflight_btn.clicked.connect(lambda: self.run_demo_preflight(False))
        self.demo_preflight_btn.setObjectName("primary")
        self.demo_start_btn=QPushButton("▶  START DEMO BOT"); self.demo_start_btn.setObjectName("primary"); self.demo_start_btn.setEnabled(False); self.demo_start_btn.clicked.connect(self.start_demo_bot)
        self.demo_stop_btn=QPushButton("■  STOP BOT"); self.demo_stop_btn.setObjectName("danger"); self.demo_stop_btn.setEnabled(False); self.demo_stop_btn.clicked.connect(lambda: self.stop_demo_bot("Stop button pressed by user."))
        controls.addWidget(self.demo_preflight_btn); controls.addWidget(self.demo_start_btn); controls.addWidget(self.demo_stop_btn); il.addLayout(controls)
        self.demo_consent=QCheckBox("I confirm the account displayed above is my £1,000 cTrader DEMO account and authorise automatic DEMO orders after the safety checks pass.")
        self.demo_consent.toggled.connect(self.update_demo_buttons); il.addWidget(self.demo_consent)
        l.addWidget(intro)

        limits,ll=self._section("ENFORCED EXECUTION RULES", "These are hard limits in this release, not marketing estimates.")
        rules = [
            "Environment: cTrader DEMO endpoint only; LIVE accounts are rejected.",
            "Instruments: XAUUSD, EURUSD, GBPUSD and USDJPY; new entries only from completed, fresh cTrader M5 candles.",
            "Strategy: EMA20 / EMA50 trend filter with RSI14; ATR14 stop distance; fixed 2R take-profit.",
            "Risk: user ceiling 0.05%–0.25% per trade; Ollama can only reduce it, never increase it.",
            "Account limits: maximum one open account position, maximum eight bot trades per UTC day, daily equity-loss stop no higher than 1.0%.",
            "Execution: broker expected-margin check, no duplicate order retry, reconcile fills, then verify broker-side SL and TP.",
            "Failure handling: if protection cannot be verified, attempt emergency close; if close cannot be verified, lock the day and stop the bot.",
            "No martingale, no grid, no averaging down, no stale-price entries, no trading when AI output or conversion quotes are unavailable.",
            "STOP BOT blocks new entries. Existing protected positions retain broker-side SL/TP and remain monitored; Stop does not flatten a position automatically.",
        ]
        for text in rules:
            lab=QLabel("•  "+text); lab.setWordWrap(True); lab.setObjectName("muted"); ll.addWidget(lab)
        l.addWidget(limits)

        pre,prl=self._section("PRE-FLIGHT REPORT", "Preflight is read-only: it checks DEMO identity, OAuth trade scope, broker account rights, symbol contracts, four M5 histories, Ollama, existing positions and daily guard. It never submits an order.")
        self.demo_preflight_output=QPlainTextEdit(); self.demo_preflight_output.setReadOnly(True); self.demo_preflight_output.setMaximumHeight(190)
        self.demo_preflight_output.setPlaceholderText("Run safety preflight to check account permissions, risk settings, AI availability and historical coverage.")
        prl.addWidget(self.demo_preflight_output); l.addWidget(pre)

        activity,al=self._section("DEMO EXECUTION ACTIVITY", "Each candidate is evaluated once per newly completed cTrader M5 candle. An ambiguous order response is reconciled and never blindly retried.")
        self.demo_activity=QPlainTextEdit(); self.demo_activity.setReadOnly(True); self.demo_activity.setMaximumBlockCount(400); self.demo_activity.setMinimumHeight(180)
        al.addWidget(self.demo_activity); l.addWidget(activity,1)
        return self._scroll_page(w)

    def _execution_health_text(self):
        if self.demo_bot_running:
            return "●  Order execution          DEMO BOT RUNNING"
        if self.ctrader_session is not None:
            context = self.ctrader_session.trading_context()
            if context.get("trading_permission") and context.get("access_rights") == 0 and context.get("is_live") is False:
                return "●  Order execution          DEMO AUTHORISED · BOT STOPPED"
            if context.get("connected"):
                return "●  Order execution          Needs account trading rights / OAuth trading scope"
        return "●  Order execution          DEMO ONLY · STOPPED"

    def _invalidate_demo_preflight(self, reason="settings changed"):
        self.demo_preflight_result = None
        self.demo_preflight_at = 0.0
        if hasattr(self, "demo_preflight_output") and reason:
            self.demo_preflight_output.appendPlainText("Preflight invalidated: " + str(reason))
        if hasattr(self, "demo_start_btn"):
            self.update_demo_buttons()

    def update_demo_buttons(self, *_):
        if not hasattr(self, "demo_start_btn"):
            return
        ready = bool(self.demo_preflight_result and time.monotonic() - self.demo_preflight_at <= 300)
        execution_busy = bool(self.demo_execution_worker and self.demo_execution_worker.isRunning())
        monitor_busy = bool(self.demo_monitor_worker and self.demo_monitor_worker.isRunning())
        self.demo_start_btn.setEnabled(bool(ready and self.demo_consent.isChecked() and not self.demo_bot_running and not execution_busy and not monitor_busy))
        self.demo_preflight_btn.setEnabled(not self.demo_bot_running and not (self.demo_preflight_worker and self.demo_preflight_worker.isRunning()))
        self.demo_stop_btn.setEnabled(self.demo_bot_running)

    def refresh_demo_status(self):
        if not hasattr(self, "demo_trading_status"):
            return
        if self.demo_bot_running:
            state = "●  DEMO BOT RUNNING — scanning for fresh completed M5 candles"
            obj = "positive"
        elif self.connected and self.ctrader_session is not None:
            context = self.ctrader_session.trading_context()
            if not context.get("trading_permission"):
                state = "●  CONNECTED, READ-ONLY TOKEN — re-authorise with trading permission"
                obj = "warning"
            elif context.get("access_rights") != 0:
                state = "●  ACCOUNT DOES NOT HAVE FULL TRADING RIGHTS — entries blocked"
                obj = "negative"
            else:
                state = "●  DEMO ACCOUNT CONNECTED — BOT STOPPED"
                obj = "warning"
        else:
            state = "●  BOT STOPPED — cTrader DEMO disconnected"
            obj = "warning"
        self.demo_trading_status.setText(state); self.demo_trading_status.setObjectName(obj)
        self.demo_trading_status.style().unpolish(self.demo_trading_status); self.demo_trading_status.style().polish(self.demo_trading_status)
        if self.ctrader_session is not None:
            ctx = self.ctrader_session.trading_context()
            balance = ctx.get("balance")
            currency = ctx.get("deposit_currency", "account currency")
            balance_text = f"{balance:,.2f} {currency}" if balance is not None else "balance pending"
            env = "DEMO" if ctx.get("is_live") is False else "NOT VERIFIED DEMO"
            self.demo_account_summary.setText(f"Environment: {env}  ·  Account ID: {ctx.get('account_id') or '—'}  ·  Balance: {balance_text}  ·  OAuth trading scope: {'yes' if ctx.get('trading_permission') else 'no'}  ·  Broker FULL_ACCESS: {'yes' if ctx.get('access_rights') == 0 else 'no'}")
        self.update_demo_buttons()
        if hasattr(self, "health_execution"):
            self.health_execution.setText(self._execution_health_text())
            self.health_execution.style().unpolish(self.health_execution); self.health_execution.style().polish(self.health_execution)
        if hasattr(self, "metric_mode"):
            self.metric_mode.set_value("DEMO AUTO" if self.demo_bot_running else "DEMO STOPPED")
            self.metric_mode.set_hint("Orders only on your explicitly authorised cTrader DEMO account")
        if hasattr(self, "footer_mode"):
            self.footer_mode.setText("DEMO AUTO RUNNING" if self.demo_bot_running else "DEMO STOPPED")

    def run_demo_preflight(self, start_after=False):
        if self.demo_preflight_worker and self.demo_preflight_worker.isRunning():
            return
        if self.demo_bot_running:
            return
        if self.demo_execution_worker and self.demo_execution_worker.isRunning():
            self.demo_preflight_output.setPlainText("BLOCKED: a previous order/execution task is still being reconciled. Wait for its result before running preflight.")
            return
        if self.demo_monitor_worker and self.demo_monitor_worker.isRunning():
            self.demo_preflight_output.setPlainText("BLOCKED: the account safety monitor is still reconciling positions. Wait for it to finish.")
            return
        if self.ctrader_session is None:
            self.demo_preflight_output.setPlainText("BLOCKED: connect and authorise your cTrader DEMO account first.")
            return
        if not self.ollama_model.currentText().strip():
            self.demo_preflight_output.setPlainText("BLOCKED: select an installed local Ollama model first.")
            return
        self.demo_start_after_preflight = bool(start_after)
        self.demo_preflight_result = None; self.update_demo_buttons()
        self.demo_preflight_btn.setEnabled(False); self.demo_preflight_btn.setText("CHECKING…")
        self.demo_preflight_output.setPlainText("Running safety checks. This step is read-only; no orders will be submitted…")
        self.demo_preflight_worker = DemoPreflightWorker(
            self.ctrader_session, self.store.path, self.ollama_model.currentText().strip(),
            self.risk_slider.value() * 0.05, self.daily_loss.value(), self.max_trades.value(), self
        )
        self.demo_preflight_worker.completed.connect(self.on_demo_preflight_completed)
        self.demo_preflight_worker.failed.connect(self.on_demo_preflight_failed)
        self.demo_preflight_worker.finished.connect(self._demo_preflight_finished)
        self.demo_preflight_worker.start()

    def _demo_preflight_finished(self):
        self.demo_preflight_btn.setText("RUN SAFETY PREFLIGHT")
        self.demo_preflight_btn.setEnabled(not self.demo_bot_running)
        self.update_demo_buttons()

    def on_demo_preflight_completed(self, result):
        self.demo_preflight_result = dict(result)
        self.demo_preflight_at = time.monotonic()
        history = result.get("history", {})
        lines = [
            "PREFLIGHT PASSED — no order was submitted during these checks.",
            f"Account: {result['account_id']} (cTrader DEMO)",
            f"Balance: {result['balance']:,.2f} {result['currency']}",
            f"OAuth trading permission: GRANTED; account rights: FULL_ACCESS",
            f"Ollama model: {result['model']} (local)",
            f"Risk ceiling: {result['risk_ceiling_pct']:.2f}% | Daily equity stop: {result['daily_loss_pct']:.2f}% | Max trades/day: {result['max_trades_per_day']}",
            "Validated M5 history: " + ", ".join(f"{sym} {count:,}" for sym, count in sorted(history.items())),
            result.get("market_note", "Waiting for fresh market updates."),
            "NEXT: tick the DEMO consent box and press START DEMO BOT. A second confirmation is required.",
        ]
        self.demo_preflight_output.setPlainText("\n".join(lines))
        self.demo_activity.appendPlainText("PREFLIGHT PASSED for demo account " + str(result["account_id"]))
        self.demo_trading_status.setText("●  PREFLIGHT PASSED — DEMO BOT IS STILL STOPPED")
        self.demo_trading_status.setObjectName("warning")
        self.log("INFO", "DEMO PREFLIGHT", "Passed checks for DEMO account " + str(result["account_id"]) + "; no order was submitted.")
        self.update_demo_buttons()
        should_start = self.demo_start_after_preflight
        self.demo_start_after_preflight = False
        if should_start:
            QTimer.singleShot(0, self.start_demo_bot)

    def on_demo_preflight_failed(self, message):
        self.demo_preflight_result = None; self.demo_preflight_at = 0.0
        self.demo_preflight_output.setPlainText("PREFLIGHT BLOCKED\n\n" + str(message) + "\n\nNo order was submitted.")
        self.demo_trading_status.setText("●  PREFLIGHT BLOCKED — DEMO BOT STOPPED")
        self.demo_trading_status.setObjectName("negative")
        self.demo_activity.appendPlainText("PREFLIGHT BLOCKED: " + str(message))
        self.log("ERROR", "DEMO PREFLIGHT", str(message))
        self.demo_start_after_preflight = False
        self.update_demo_buttons()

    def start_demo_bot(self):
        if self.demo_execution_worker and self.demo_execution_worker.isRunning():
            QMessageBox.warning(self, "Execution still running", "A previous broker order is still being reconciled. Wait for the Activity log to confirm its final state before starting again.")
            return
        if self.demo_monitor_worker and self.demo_monitor_worker.isRunning():
            QMessageBox.warning(self, "Safety monitor running", "The broker safety monitor is still reconciling positions. Wait for it to finish before starting the bot.")
            return
        if not self.demo_consent.isChecked():
            QMessageBox.warning(self, "DEMO consent required", "Tick the consent box to confirm the displayed cTrader account is your DEMO account.")
            return
        if not self.demo_preflight_result or time.monotonic() - self.demo_preflight_at > 300:
            self.run_demo_preflight(start_after=True)
            return
        result = self.demo_preflight_result
        confirmation = (
            "You are about to enable AUTOMATIC ORDER SUBMISSION on this cTrader DEMO account only.\n\n"
            f"Account ID: {result['account_id']}\nBalance: {result['balance']:,.2f} {result['currency']}\n"
            f"Maximum risk per trade: {result['risk_ceiling_pct']:.2f}% (AI can only reduce)\n"
            f"Daily equity loss stop: {result['daily_loss_pct']:.2f}%\nMaximum positions: 1\nMaximum trades per UTC day: {result['max_trades_per_day']}\n"
            "Instruments: XAUUSD, EURUSD, GBPUSD, USDJPY\nStrategy timeframe: completed M5 candles\n"
            "Orders: market orders with broker-side stop-loss and take-profit.\n\n"
            "The bot will wait for a fresh subsequent cTrader market update. It will not trade from weekend snapshots or stale prices.\n\n"
            "START THE DEMO BOT?"
        )
        answer = QMessageBox.question(self, "Confirm DEMO automatic trading", confirmation,
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        context = self.ctrader_session.trading_context() if self.ctrader_session else {}
        try:
            from engine.demo_execution import require_demo_trading_ready
            require_demo_trading_ready(context)
            if context.get("is_limited_risk"):
                raise PermissionError("Limited-risk demo account not supported.")
        except Exception as exc:
            self._invalidate_demo_preflight("account state changed before Start")
            QMessageBox.critical(self, "DEMO execution blocked", str(exc))
            return
        self.demo_stop_event.clear(); self.demo_bot_running = True
        self.demo_signal_queue.clear(); self.demo_queued.clear(); self.demo_last_queued_candle.clear()
        self.demo_preflight_at = time.monotonic()
        self.demo_monitor_timer.start()
        self.demo_activity.appendPlainText("DEMO BOT STARTED — waiting for fresh completed M5 candles.")
        self.log("WARNING", "DEMO BOT", f"Started automatic DEMO trading for account {context['account_id']} with {result['risk_ceiling_pct']:.2f}% maximum per-trade risk and {result['daily_loss_pct']:.2f}% daily equity stop.")
        self.refresh_demo_status(); self.refresh_feed_state(); self.monitor_demo_account()

    def stop_demo_bot(self, reason="Stopped by user."):
        was_running = self.demo_bot_running
        self.demo_bot_running = False
        self.demo_stop_event.set()
        self.demo_signal_queue.clear(); self.demo_queued.clear()
        if was_running:
            self.demo_activity.appendPlainText("DEMO BOT STOPPED: " + str(reason))
            self.log("WARNING", "DEMO BOT", str(reason) + " Existing protected positions are not flattened by Stop; broker-side SL/TP and monitoring remain in force.")
        self.refresh_demo_status()
        # Keep the safety monitor running while any bot-owned position remains.
        if self.ctrader_session is not None:
            ctx = self.ctrader_session.trading_context()
            bot_open = any(str(getattr(getattr(pos, "tradeData", None), "label", "")).startswith("MT5AT_DEMO_") for pos in ctx.get("positions", []))
            worker_busy = bool(self.demo_execution_worker and self.demo_execution_worker.isRunning())
            if bot_open or worker_busy:
                if not self.demo_monitor_timer.isActive(): self.demo_monitor_timer.start()
                QTimer.singleShot(0, self.monitor_demo_account)
            else:
                self.demo_monitor_timer.stop()

    def queue_demo_candidate(self, symbol, candle_time_ms):
        if not self.demo_bot_running or symbol not in WATCHLIST:
            return
        key = (str(symbol).upper(), int(candle_time_ms))
        if key in self.demo_queued or self.demo_last_queued_candle.get(key[0]) == key[1]:
            return
        self.demo_queued.add(key); self.demo_last_queued_candle[key[0]] = key[1]
        self.demo_signal_queue.append(key)
        if len(self.demo_signal_queue) > 8:
            dropped = self.demo_signal_queue.pop(0); self.demo_queued.discard(dropped)
            self.log("WARNING", "DEMO QUEUE", "Old unprocessed M5 signal candidate dropped; the bot will not enter on a delayed candle.")
        QTimer.singleShot(0, self.process_next_demo_candidate)

    def process_next_demo_candidate(self):
        if not self.demo_bot_running:
            return
        if self.demo_execution_worker and self.demo_execution_worker.isRunning():
            return
        if not self.demo_signal_queue:
            return
        symbol, candle_time_ms = self.demo_signal_queue.pop(0)
        self.demo_queued.discard((symbol, candle_time_ms))
        if self.demo_stop_event.is_set() or not self.connected or self.ctrader_session is None:
            self.stop_demo_bot("Broker disconnected or stop requested before signal processing.")
            return
        context = self.ctrader_session.trading_context()
        try:
            from engine.demo_execution import require_demo_trading_ready
            require_demo_trading_ready(context)
        except Exception as exc:
            self.stop_demo_bot("Execution permission/state changed: " + str(exc))
            return
        model = self.ollama_model.currentText().strip()
        self.demo_execution_worker = DemoExecutionWorker(
            self.ctrader_session, self.store.path, symbol, candle_time_ms, model,
            min(0.25, self.risk_slider.value() * 0.05), self.daily_loss.value(),
            self.max_trades.value(), self.demo_stop_event, self
        )
        self.demo_execution_worker.completed.connect(self.on_demo_execution_completed)
        self.demo_execution_worker.failed.connect(self.on_demo_execution_failed)
        self.demo_execution_worker.log.connect(self.log)
        self.demo_execution_worker.finished.connect(self._demo_execution_finished)
        self.demo_activity.appendPlainText(f"Evaluating {symbol} M5 close {datetime.fromtimestamp(candle_time_ms/1000, timezone.utc).isoformat()}.")
        self.demo_execution_worker.start()

    def _demo_execution_finished(self):
        self.demo_execution_worker = None
        self.update_demo_buttons()
        if self.demo_bot_running:
            QTimer.singleShot(0, self.process_next_demo_candidate)
        else:
            self.refresh_demo_status()

    def on_demo_execution_completed(self, result):
        status = str(result.get("status", "UNKNOWN"))
        message = str(result.get("message", status))
        if status == "OPEN_PROTECTED":
            message = (f"OPEN & PROTECTED: {result['side']} {result['symbol']} position {result['position_id']} @ {result['entry']}; "
                       f"SL {result['stop_loss']} / TP {result['take_profit']}; effective risk {result['effective_risk_pct']:.3f}%.")
            self.demo_signal_queue.clear(); self.demo_queued.clear()
        elif status == "NO_SIGNAL":
            message = f"{result.get('symbol')}: no trade signal on this completed M5 candle."
        elif status == "POSITION_OPEN":
            self.demo_signal_queue.clear(); self.demo_queued.clear()
        self.demo_activity.appendPlainText(message)
        self.log("INFO" if status not in {"OPEN_PROTECTED"} else "SUCCESS", "DEMO EXECUTION", message)
        self.refresh_demo_status()

    def on_demo_execution_failed(self, message):
        self.demo_activity.appendPlainText("EXECUTION BLOCKED / ERROR: " + str(message))
        self.log("ERROR", "DEMO EXECUTION", str(message))
        # Any unexpected error/ambiguous state is fail-stop. The worker has its
        # own no-retry and emergency-close logic for an order already submitted.
        self.stop_demo_bot("Execution worker reported an error; bot stopped fail-closed: " + str(message))

    def monitor_demo_account(self):
        if self.demo_monitor_worker and self.demo_monitor_worker.isRunning():
            return
        if self.ctrader_session is None or not self.connected:
            self.demo_monitor_timer.stop()
            return
        if not self.demo_bot_running:
            ctx = self.ctrader_session.trading_context()
            bot_open = any(str(getattr(getattr(pos, "tradeData", None), "label", "")).startswith("MT5AT_DEMO_") for pos in ctx.get("positions", []))
            worker_busy = bool(self.demo_execution_worker and self.demo_execution_worker.isRunning())
            if not bot_open and not worker_busy:
                self.demo_monitor_timer.stop(); return
        if self.demo_execution_worker and self.demo_execution_worker.isRunning():
            return
        self.demo_monitor_worker = DemoMonitorWorker(self.ctrader_session, self.store.path, self.daily_loss.value(), self)
        self.demo_monitor_worker.completed.connect(self.on_demo_monitor_completed)
        self.demo_monitor_worker.failed.connect(self.on_demo_monitor_failed)
        self.demo_monitor_worker.log.connect(self.log)
        self.demo_monitor_worker.start()

    def on_demo_monitor_completed(self, result):
        status = result.get("status")
        self.demo_activity.appendPlainText(f"Safety monitor: {status}; equity {result.get('equity', 0):.2f}; daily loss {result.get('daily_loss_pct', 0):.3f}%.")
        if status == "DAILY_LOSS_LOCKED":
            self.stop_demo_bot(result.get("reason", "Daily loss limit reached."))
        elif not self.demo_bot_running and not result.get("bot_positions", 0):
            self.demo_monitor_timer.stop()

    def on_demo_monitor_failed(self, message):
        self.demo_activity.appendPlainText("SAFETY MONITOR FAILED: " + str(message))
        self.log("CRITICAL", "DEMO SAFETY", str(message))
        # Fail-stop entries. If still connected and a bot-owned position remains,
        # keep a slower retry loop for the equity/close monitor.
        was_running = self.demo_bot_running
        self.demo_bot_running = False
        self.demo_stop_event.set()
        self.demo_signal_queue.clear(); self.demo_queued.clear()
        if was_running:
            self.log("CRITICAL", "DEMO BOT", "New entries disabled because safety monitoring failed. Broker-side SL/TP remain in place.")
        context = self.ctrader_session.trading_context() if self.ctrader_session else {}
        bot_open = any(str(getattr(getattr(p, "tradeData", None), "label", "")).startswith("MT5AT_DEMO_")
                       for p in context.get("positions", []))
        if self.connected and bot_open:
            self.demo_monitor_timer.setInterval(30000)
            self.demo_monitor_timer.start()
            QTimer.singleShot(15000, self.monitor_demo_account)
        else:
            self.demo_monitor_timer.stop()
        self.refresh_demo_status()

    def settings_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("MARKET CONFIGURATION","Choose which instruments and timeframe you intend to research. These settings do not trigger trades.")
        f=QFormLayout(); self.symbols=QComboBox(); self.symbols.addItems(["XAUUSD, EURUSD, GBPUSD, USDJPY","XAUUSD, EURUSD","XAUUSD only"])
        self.tf=QComboBox(); self.tf.addItems(["M5 — fast (recommended)","M1 — very fast / noisy","M15 — slower"])
        f.addRow("Watchlist",self.symbols); f.addRow("Research timeframe",self.tf); pl.addLayout(f); l.addWidget(p)
        rp,rpl=self._section("RISK CEILING","Adaptive risk logic can reduce the ceiling but can never increase it.")
        self.risk_slider=QSlider(Qt.Orientation.Horizontal); self.risk_slider.setRange(1,5); self.risk_slider.setValue(5); self.risk_slider.setTickInterval(1); self.risk_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.risk_value=QLabel("0.25% maximum risk per trade"); self.risk_value.setStyleSheet("font-size:17pt;font-weight:700;color:#18b7f2")
        # These labels must exist before the slider is connected or its saved
        # value is restored below. Restoring QSettings can emit valueChanged
        # immediately during window construction.
        self.risk_preview=QLabel("MAXIMUM RISK  0.25%   •   EXAMPLE SCALED RISK —")
        self.risk_preview.setObjectName("warning"); self.risk_preview.setWordWrap(True)
        self.risk_hint=QLabel("Illustrative rules-based scaling only. No live strategy signal or order execution is active.")
        self.risk_hint.setObjectName("muted"); self.risk_hint.setWordWrap(True)
        self.risk_slider.valueChanged.connect(self.update_risk_display)
        rpl.addWidget(self.risk_value); rpl.addWidget(self.risk_slider)
        rpl.addWidget(self.risk_preview); rpl.addWidget(self.risk_hint)
        rpl.addWidget(QLabel("DEMO EXECUTION LIMIT: 0.05%–0.25%, in 0.05% increments.")); l.addWidget(rp)
        limits,ll=self._section("ACCOUNT PROTECTION LIMITS","These limits are enforced by the DEMO execution and monitoring workers.")
        lf=QFormLayout(); self.daily_loss=QDoubleSpinBox(); self.daily_loss.setRange(.1,1.0); self.daily_loss.setSingleStep(.1); self.daily_loss.setValue(1.0); self.daily_loss.setSuffix(" %")
        self.max_positions=QSpinBox(); self.max_positions.setRange(1,1); self.max_positions.setValue(1)
        self.max_trades=QSpinBox(); self.max_trades.setRange(1,8); self.max_trades.setValue(8)
        lf.addRow("Daily equity loss stop",self.daily_loss); lf.addRow("Maximum simultaneous positions",self.max_positions); lf.addRow("Maximum trades per day",self.max_trades); ll.addLayout(lf)
        b=QPushButton("Validate and save settings"); b.setObjectName("primary"); b.clicked.connect(self.validate_risk); ll.addWidget(b); l.addWidget(limits)
        self.risk_slider.valueChanged.connect(lambda _v: self._invalidate_demo_preflight("risk ceiling changed"))
        self.daily_loss.valueChanged.connect(lambda _v: self._invalidate_demo_preflight("daily loss limit changed"))
        self.max_trades.valueChanged.connect(lambda _v: self._invalidate_demo_preflight("daily trade limit changed"))
        self.risk_slider.setValue(min(5, max(1, int(self.settings.value("risk_slider", 5)))))
        self.daily_loss.setValue(min(1.0, max(.1, float(self.settings.value("daily_loss", 1.0)))))
        self.max_positions.setValue(1); self.max_trades.setValue(min(8, max(1, int(self.settings.value("max_trades",8)))))
        self.tf.setCurrentIndex(int(self.settings.value("timeframe_index",0))); self.symbols.setCurrentIndex(int(self.settings.value("watchlist_index",0)))
        self.update_risk_display(self.risk_slider.value()); l.addStretch(); return self._scroll_page(w)

    def backtest_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("HISTORICAL CSV BACKTEST","Research-only backtesting on imported OHLC CSV data. Transaction costs and live execution are not modelled.")
        f=QFormLayout(); self.symbol=QComboBox(); self.symbol.setEditable(True); self.symbol.addItems(WATCHLIST); self.timeframe=QComboBox(); self.timeframe.addItems(["M5","M1","M15"])
        self.bt_risk=QDoubleSpinBox(); self.bt_risk.setRange(.05,1); self.bt_risk.setSingleStep(.05); self.bt_risk.setValue(.25); self.bt_risk.setSuffix(" %")
        f.addRow("Symbol label",self.symbol); f.addRow("Timeframe label",self.timeframe); f.addRow("Risk per trade",self.bt_risk); pl.addLayout(f)
        b=QPushButton("Import OHLC CSV and run backtest"); b.setObjectName("primary"); b.clicked.connect(self.do_backtest); pl.addWidget(b); l.addWidget(p)
        out,ol=self._section("RESULTS"); self.bt_output=QPlainTextEdit(); self.bt_output.setReadOnly(True); self.bt_output.setPlaceholderText("Expected CSV columns: time, open, high, low, close."); ol.addWidget(self.bt_output); l.addWidget(out,1)
        return self._scroll_page(w)

    def journal_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12)
        p,pl=self._section("APPLICATION ACTIVITY","Diagnostics and events recorded locally on this PC.")
        self.journal=QPlainTextEdit(); self.journal.setReadOnly(True); self.journal.setMaximumBlockCount(1500); pl.addWidget(self.journal)
        b=QPushButton("Refresh activity"); b.clicked.connect(self.refresh_log); pl.addWidget(b); l.addWidget(p,1)
        return self._scroll_page(w)

    def connect_ctrader(self):
        monitor_active = bool(self.demo_monitor_timer and self.demo_monitor_timer.isActive())
        monitor_busy = bool(self.demo_monitor_worker and self.demo_monitor_worker.isRunning())
        if self.demo_bot_running or (self.demo_execution_worker and self.demo_execution_worker.isRunning()) or monitor_active or monitor_busy:
            QMessageBox.warning(self, "DEMO protection active", "The bot or its position-safety monitor is active. Do not replace the cTrader session while an app-owned position is being monitored. Stop entries and wait until all bot-owned positions are closed.")
            return
        cid=self.client_id.text().strip(); secret=self.client_secret.text().strip()
        if not cid or not secret: QMessageBox.warning(self,"Missing API credentials","Enter your cTrader Client ID and Client Secret."); return
        try:
            keyring.set_password("MT5AutoTrader","ctrader_client_id",cid); keyring.set_password("MT5AutoTrader","ctrader_client_secret",secret)
        except Exception as e: QMessageBox.critical(self,"Secure storage unavailable",f"Windows Credential Manager could not store the credentials: {e}"); return
        self._invalidate_demo_preflight("cTrader re-authorisation started")
        self.connect_btn.setEnabled(False); self.broker_status.setText("Preparing secure cTrader DEMO authorisation with trading permission…")
        self.broker_thread=QThread(self); self.broker_worker=BrokerConnectWorker(cid,secret); self.broker_worker.moveToThread(self.broker_thread)
        self.broker_thread.started.connect(self.broker_worker.run); self.broker_worker.status.connect(self.on_broker_status); self.broker_worker.quote.connect(self.on_market_quote)
        self.broker_worker.session_ready.connect(self.on_session_ready)
        self.broker_worker.authorize.connect(lambda url:QDesktopServices.openUrl(QUrl(url)))
        self.broker_worker.finished.connect(lambda:self.connect_btn.setEnabled(True)); self.broker_worker.finished.connect(self.broker_thread.quit); self.broker_thread.start()

    def on_session_ready(self, session):
        self.ctrader_session = session
        self._invalidate_demo_preflight("cTrader session changed")
        self.log("INFO", "BROKER", "Authenticated cTrader DEMO session is ready. Order execution remains stopped until DEMO preflight and explicit consent.")

    def on_broker_status(self,message):
        self.broker_status.setText(message)
        if "CONNECTED — cTrader DEMO account" in message:
            self.connected=True; self.connection_badge.setText("●  DEMO CONNECTED"); self.connection_badge.setObjectName("positive")
            self.metric_connection.set_value("Connected"); self.metric_connection.set_hint("cTrader demo account authenticated")
            match=re.search(r"account (\d+)",message,re.IGNORECASE)
            if match:
                self.account_id=match.group(1)
                self.account_id_label.setText("Account ID  "+self.account_id)
            self.engine_status.setText("cTrader demo account authenticated")
            self.log("INFO","BROKER",message)
        elif message.startswith(("DISCONNECTED","CONNECTION FAILED","ERROR","CONNECTION ERROR")):
            self.connected=False
            if self.demo_bot_running:
                self.stop_demo_bot("cTrader connection lost; entry engine stopped fail-closed.")
            self._invalidate_demo_preflight("cTrader connection status changed")
            self.connection_badge.setText("●  DISCONNECTED"); self.connection_badge.setObjectName("negative")
            self.metric_connection.set_value("Disconnected"); self.metric_connection.set_hint("Saved quotes remain available")
            self.engine_status.setText("Broker connection unavailable")
            self.log("ERROR","BROKER",message)
        elif message.startswith(("Spot subscription queued","Live price subscription")):
            self.engine_status.setText("Account authenticated · initial market snapshots requested")
            self.log("INFO","MARKET DATA",message)
        elif message.startswith("DEMO RECONCILED"):
            self.log("INFO", "BROKER", message)
            # If Windows/app exited unexpectedly while an app-owned demo position
            # was open, restore monitor-only mode. Never auto-resume new entries.
            QTimer.singleShot(0, self.recover_demo_monitor)
        else:self.log("INFO","BROKER",message)
        self.connection_badge.style().unpolish(self.connection_badge); self.connection_badge.style().polish(self.connection_badge)
        self.refresh_feed_state()
        if hasattr(self, "demo_trading_status"):
            self.refresh_demo_status()


    def recover_demo_monitor(self):
        if self.demo_bot_running or self.ctrader_session is None or not self.connected:
            return
        context = self.ctrader_session.trading_context()
        bot_positions = [p for p in context.get("positions", [])
                         if str(getattr(getattr(p, "tradeData", None), "label", "")).startswith("MT5AT_DEMO_")]
        if not bot_positions:
            return
        if not context.get("trading_permission") or context.get("access_rights") not in (0, 1):
            self.demo_activity.appendPlainText(
                "RECOVERY WARNING: an MT5 Auto Trader DEMO position is open, but this session cannot run the local safety monitor. "
                "Broker-side SL/TP remain at cTrader; inspect the position manually and re-authorise trading permission."
            )
            self.log("CRITICAL", "DEMO RECOVERY", "Bot-labelled DEMO position detected but trading permission/close-only rights are unavailable.")
            return
        self.demo_activity.appendPlainText(
            f"RECOVERY: found {len(bot_positions)} bot-owned DEMO position(s). New entries remain STOPPED; restarting monitor-only protection."
        )
        self.log("WARNING", "DEMO RECOVERY", f"Found {len(bot_positions)} bot-owned position(s); monitor-only mode restored; no new orders will be submitted.")
        self.demo_monitor_timer.start()
        QTimer.singleShot(0, self.monitor_demo_account)

    def on_market_quote(self,quote):
        symbol=quote.get("symbol")
        if symbol not in WATCHLIST:return
        bid=quote.get("bid"); ask=quote.get("ask"); event_ts=quote.get("timestamp")
        timestamp_verified=bool(event_ts)
        try:
            stamp=datetime.fromtimestamp(float(event_ts)/1000,timezone.utc).isoformat(timespec="milliseconds") if timestamp_verified else datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        except (TypeError,ValueError,OSError):
            timestamp_verified=False; stamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        event_kind=quote.get("event_kind","initial_snapshot")
        self.latest_quote_stamp[symbol]=stamp
        self.last_quote_received[symbol]=time.monotonic()
        if event_kind=="market_update": self.last_market_update_received[symbol]=time.monotonic()
        source=("PRICE UPDATE" if event_kind=="market_update" else "INITIAL SNAPSHOT")
        if not timestamp_verified: source += " · UNVERIFIED TIME"
        elif max(0.0,(datetime.now(timezone.utc)-datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(timezone.utc)).total_seconds()) >= 90:
            source += " · STALE"
        self.quote_meta[symbol]={"stamp":stamp,"event_kind":event_kind,"source":source,"timestamp_verified":timestamp_verified}
        self._set_quote_values(symbol,bid,ask,stamp,source)
        if event_kind=="market_update":
            self.engine_status.setText("cTrader connected · receiving subsequent price updates")
        elif self.connected:
            self.engine_status.setText("cTrader connected · latest spot snapshots loaded")
        now=time.monotonic()
        if now-self.last_quote_persist.get(symbol,0)>=1.0:
            try:self.store.save_quote(symbol,bid,ask,stamp); self.last_quote_persist[symbol]=now
            except Exception as exc:self.log("ERROR","DATA",f"Could not persist quote: {exc}")
        if bid is not None and ask is not None:
            mid=(bid+ask)/2; points=self.price_points.setdefault(symbol,[]); points.append(mid)
            if len(points)>2000:del points[:-2000]
            if symbol not in self.session_baseline:self.session_baseline[symbol]=mid
            if symbol==self.chart_symbol and not self.chart_refresh_timer.isActive():self.chart_refresh_timer.start()
            # Build real, timestamped OHLC from subsequent broker market updates.
            # Initial weekend snapshots and unverified timestamps never become candles.
            source_is_fresh=False
            if timestamp_verified and event_kind=="market_update":
                try:
                    source_is_fresh=max(0.0,(datetime.now(timezone.utc)-datetime.fromtimestamp(float(event_ts)/1000,timezone.utc)).total_seconds())<90
                except (TypeError,ValueError,OSError):
                    source_is_fresh=False
            if event_kind=="market_update" and timestamp_verified and source_is_fresh:
                try:
                    closed=self.candle_aggregator.update(symbol,int(float(event_ts)),mid)
                    for candle in closed:
                        tf=candle.pop("timeframe"); candle_symbol=candle.pop("symbol")
                        self.store.save_candles(candle_symbol,tf,[candle])
                        self._auto_risk_candle_closed(candle_symbol,tf,candle["time_ms"])
                        if tf == "M5":
                            self.queue_demo_candidate(candle_symbol, int(candle["time_ms"]))
                    if closed:
                        self.refresh_dashboard_coverage()
                        if symbol==self.chart_symbol and self.chart_tf_selector.currentText() in {x["timeframe"] for x in closed}:
                            if not self.chart_refresh_timer.isActive():self.chart_refresh_timer.start()
                except Exception as exc:
                    self.log("ERROR","LIVE OHLC",f"Could not aggregate cTrader market updates: {exc}")
        if now-self.last_quote_log.get(symbol,0)>=10:
            self.log("DEBUG","QUOTE",f"{symbol} bid={bid} ask={ask} event={event_kind} source_ts={stamp}"); self.last_quote_log[symbol]=now
        self.refresh_feed_state()

    def change_chart_symbol(self,symbol):
        self.chart_symbol=symbol; self.refresh_price_chart()

    def refresh_dashboard_coverage(self):
        if not hasattr(self,"dashboard_coverage_table"):
            return
        timeframe=self.chart_tf_selector.currentText() if hasattr(self,"chart_tf_selector") else "M5"
        rows=self.store.candle_summary(timeframe)
        by_symbol={sym:{"count":0,"first":None,"last":None,"sources":set()} for sym in WATCHLIST}
        for symbol,tf,count,first,last,sources in rows:
            if symbol not in by_symbol:continue
            row=by_symbol[symbol]; row["count"]=int(count); row["first"]=int(first) if first is not None else None; row["last"]=int(last) if last is not None else None
            row["sources"].update(str(sources or "").split(","))
        def fmt(ms):
            return datetime.fromtimestamp(ms/1000,timezone.utc).strftime("%Y-%m-%d %H:%M") if ms is not None else "—"
        self.dashboard_coverage_table.setRowCount(len(WATCHLIST))
        total=0
        for row_index,symbol in enumerate(WATCHLIST):
            item=by_symbol[symbol]; total+=item["count"]
            values=[symbol,f"{item['count']:,}" if item["count"] else "0",fmt(item["first"]),fmt(item["last"]),", ".join(sorted(item["sources"])) or "No data"]
            for col,value in enumerate(values):self.dashboard_coverage_table.setItem(row_index,col,QTableWidgetItem(value))
        if hasattr(self,"history_total_hint"):
            self.history_total_hint.setText(f"{total:,} stored {timeframe} source candles across the watchlist.")

    def refresh_price_chart(self):
        if not hasattr(self,"candle_series"):
            return
        symbol=self.chart_selector.currentText() if hasattr(self,"chart_selector") else self.chart_symbol
        self.chart_symbol=symbol
        timeframe=self.chart_tf_selector.currentText() if hasattr(self,"chart_tf_selector") else "M5"
        mode=self.chart_range.currentIndex() if hasattr(self,"chart_range") else 1
        limit={0:100,1:300,2:1000,3:5000}.get(mode,300)
        try:
            candles=self.store.load_merged_candles(symbol,timeframe,limit=limit)
        except Exception as exc:
            self.chart_status.setText(f"Could not load local OHLC history: {exc}")
            return
        self.candle_series.clear()
        self.chart_axis_y.setLabelFormat("%.2f" if symbol=="XAUUSD" else ("%.3f" if symbol=="USDJPY" else "%.5f"))
        if not candles:
            self.price_chart.setTitle(f"{symbol} · {timeframe} · NO HISTORICAL CANDLES")
            self.chart_status.setText("No OHLC candles are stored for this selection. Use Data Centre to download history.")
            self.pips_label.setText("CHANGE IN VIEW  —")
            self.chart_axis_x.setRange(QDateTime.fromMSecsSinceEpoch(0),QDateTime.fromMSecsSinceEpoch(60_000))
            self.chart_axis_y.setRange(0,1)
            self.refresh_dashboard_coverage()
            return
        try:
            for row in candles:
                self.candle_series.append(QCandlestickSet(float(row["open"]),float(row["high"]),float(row["low"]),float(row["close"]),float(row["time_ms"])))
            lows=[float(row["low"]) for row in candles]; highs=[float(row["high"]) for row in candles]
            low=min(lows); high=max(highs); span=high-low
            pad=max(span*.08,abs(high)*.00002,0.00001)
            first_ms=int(candles[0]["time_ms"]); last_ms=int(candles[-1]["time_ms"])
            if last_ms<=first_ms:last_ms=first_ms+60_000
            self.chart_axis_x.setRange(QDateTime.fromMSecsSinceEpoch(first_ms),QDateTime.fromMSecsSinceEpoch(last_ms))
            self.chart_axis_y.setRange(max(0.0,low-pad),high+pad)
            self.price_chart.setTitle(f"{symbol} · {timeframe} · HISTORICAL OHLC")
            delta=float(candles[-1]["close"])-float(candles[0]["open"])
            pip_size=.01 if symbol.endswith("JPY") or symbol=="XAUUSD" else .0001
            units=delta/pip_size; unit="points" if symbol=="XAUUSD" else "pips"
            self.pips_label.setText(f"CHANGE IN VIEW  {units:+.1f} {unit}")
            from_label=datetime.fromtimestamp(first_ms/1000,timezone.utc).strftime("%d %b %Y")
            to_label=datetime.fromtimestamp(last_ms/1000,timezone.utc).strftime("%d %b %Y %H:%M UTC")
            sources=sorted({str(row.get("source","unknown")) for row in candles})
            source_text=" + ".join(sources)
            live_bars=sum(1 for row in candles if row.get("source")=="cTrader live mid")
            self.chart_status.setText(f"{len(candles):,} candles · {from_label} to {to_label} · {source_text} · {live_bars} cTrader live-mid bars in view. Historical feed prices may differ from broker execution prices.")
        except Exception as exc:
            self.candle_series.clear()
            self.chart_status.setText(f"OHLC chart could not render these candles: {exc}")
        self.refresh_dashboard_coverage()

    def open_data_folder(self):APP_DATA_DIR.mkdir(parents=True,exist_ok=True); QDesktopServices.openUrl(QUrl.fromLocalFile(str(APP_DATA_DIR)))

    def backup_data(self):
        backup_dir=APP_DATA_DIR/"exports"; backup_dir.mkdir(parents=True,exist_ok=True); path=backup_dir/f"MT5AutoTrader_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
                if Path(self.store.path).exists():z.write(self.store.path,'trading_journal.db')
                z.writestr('settings.json',json.dumps({k:self.settings.value(k) for k in self.settings.allKeys()},indent=2,default=str))
                for item in (APP_DATA_DIR/"imports").glob('*'):
                    if item.is_file():z.write(item,f"imports/{item.name}")
                z.writestr('BACKUP_INFO.txt',f"MT5 Auto Trader {APP_VERSION} backup\nCreated: {datetime.now().isoformat()}\nContains journal, saved quotes, imported CSVs and settings. API credentials remain in Windows Credential Manager and are not included.")
            self.log("INFO","BACKUP",f"Backup created: {path}"); QMessageBox.information(self,"Backup complete",f"Backup created successfully:\n\n{path}\n\nAPI credentials are not included.")
        except Exception as exc:QMessageBox.critical(self,"Backup failed",str(exc))

    def check_updates(self):
        self.update_btn.setEnabled(False); self.update_btn.setText("Checking…")
        try:
            result=check_for_update(APP_VERSION)
            if not result.get("configured"):QMessageBox.information(self,"Updates unavailable",result["message"])
            elif not result.get("available"):QMessageBox.information(self,"Up to date",f"{result['message']}\n\nInstalled: {APP_VERSION}\nLatest: {result['latest']}")
            else:
                answer=QMessageBox.question(self,"Install update",f"Version {result['latest']} is available.\n\nThe installer will be downloaded over HTTPS and checked against its SHA-256 digest. Your local trading data is stored separately. Install now?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
                if answer==QMessageBox.StandardButton.Yes:
                    installer=download_and_launch_update(result); self.log("INFO","UPDATE",f"Verified installer downloaded: {installer}"); QApplication.instance().quit()
        except Exception as exc:QMessageBox.warning(self,"Update failed",f"The update could not be checked or installed. Your current installation has not been replaced.\n\n{exc}"); self.log("ERROR","UPDATE",str(exc))
        finally:self.update_btn.setEnabled(True); self.update_btn.setText("Check updates")

    def update_risk_display(self,value):
        ceiling=value*.05
        ceiling = min(0.25, ceiling)
        self.risk_value.setText(f"{ceiling:.2f}% maximum risk per trade")
        self.settings.setValue("risk_slider",int(value))
        self.refresh_dynamic_risk_display()

    def log(self,level,category,message):
        self.store.log(level,category,message)
        if hasattr(self,"journal"):self.journal.appendPlainText(f"{level} | {category} | {message}")

    def refresh_log(self):
        try:
            with self.store.connect() as db:rows=db.execute("SELECT created_at,level,category,message FROM events ORDER BY id DESC LIMIT 300").fetchall()
            if hasattr(self,"journal"):self.journal.setPlainText("\n".join(" | ".join(map(str,row)) for row in rows))
        except Exception:pass

    def validate_risk(self):
        try:
            ceiling=self.risk_slider.value()*.05; settings=RiskSettings(ceiling,self.daily_loss.value(),self.max_positions.value(),self.max_trades.value()); settings.validate()
            self.settings.setValue("risk_slider",self.risk_slider.value()); self.settings.setValue("daily_loss",self.daily_loss.value()); self.settings.setValue("max_positions",self.max_positions.value()); self.settings.setValue("max_trades",self.max_trades.value())
            if ceiling > 0.25 or settings.max_daily_loss_pct > 1.0 or settings.max_open_positions != 1 or settings.max_trades_per_day > 8:
                raise ValueError("DEMO execution hard limits are: risk ≤0.25%, daily loss ≤1.0%, one position and eight trades/day.")
            self.settings.setValue("timeframe_index",self.tf.currentIndex()); self.settings.setValue("watchlist_index",self.symbols.currentIndex())
            self.log("INFO","RISK",f"Validated DEMO settings: risk ceiling={ceiling:.2f}%, daily stop={settings.max_daily_loss_pct:.2f}%, max positions={settings.max_open_positions}, max trades={settings.max_trades_per_day}.")
            self._invalidate_demo_preflight("risk settings saved")
            QMessageBox.information(self,"Settings saved",f"DEMO risk ceiling: {ceiling:.2f}%\nDaily equity loss stop: {settings.max_daily_loss_pct:.2f}%\nMaximum open positions: 1\nMaximum trades per UTC day: {settings.max_trades_per_day}\n\nThese values are enforced by the DEMO execution worker after a fresh safety preflight.")
        except ValueError as e:QMessageBox.warning(self,"Invalid settings",str(e))

    def do_backtest(self):
        path,_=QFileDialog.getOpenFileName(self,"Select historical OHLC CSV","","CSV files (*.csv)")
        if not path:return
        try:
            source=Path(path); import_dir=APP_DATA_DIR/"imports"; import_dir.mkdir(parents=True,exist_ok=True); stored=import_dir/f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{source.name}"
            shutil.copy2(source,stored); result=run_backtest(str(stored),risk_pct=self.bt_risk.value()); self.store.save_backtest(self.symbol.currentText(),self.timeframe.currentText(),stored.name,result)
            pf="∞" if result['profit_factor']==float('inf') else f"{result['profit_factor']:.2f}"
            self.bt_output.setPlainText(f"SYMBOL: {self.symbol.currentText()} | TIMEFRAME: {self.timeframe.currentText()}\nTrades: {result['trades']}\nWin rate: {result['win_rate']:.1f}%\nNet P/L: {result['net_pnl']:.2f}\nFinal balance: {result['final_balance']:.2f}\nProfit factor: {pf}\nMax drawdown: {result['max_drawdown_pct']:.2f}%\n\n{result['warning']}\n\nResearch baseline only; transaction costs and live execution are not modelled.")
            self.log("INFO","BACKTEST",f"Backtest completed for {self.symbol.currentText()}: {result['trades']} closed trades.")
        except Exception as e:QMessageBox.critical(self,"Backtest failed",str(e)); self.log("ERROR","BACKTEST",str(e))

    def closeEvent(self,event):
        execution_busy = bool(getattr(self, "demo_execution_worker", None) and self.demo_execution_worker.isRunning())
        monitor_active = bool(getattr(self, "demo_monitor_timer", None) and self.demo_monitor_timer.isActive())
        monitor_busy = bool(getattr(self, "demo_monitor_worker", None) and self.demo_monitor_worker.isRunning())
        if getattr(self, "demo_bot_running", False) or execution_busy or monitor_active or monitor_busy:
            answer = QMessageBox.question(self, "DEMO safety monitoring is active", "The DEMO bot, an execution task or its safety monitor is active. Closing the application stops local monitoring. Existing broker-side SL/TP remain at cTrader, but the local daily-loss monitor will no longer run.\n\nStop new entries and close the application anyway?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore(); return
            self.stop_demo_bot("Application closing; new entries halted. Existing server-side protection remains at broker.")
            if self.demo_execution_worker and self.demo_execution_worker.isRunning():
                QMessageBox.warning(self, "Execution still active", "An order/execution reconciliation is still in progress. Keep the application open until the Activity log confirms the outcome.")
                event.ignore(); return
            if self.demo_monitor_worker and self.demo_monitor_worker.isRunning():
                QMessageBox.warning(self, "Safety monitor still active", "The account safety monitor is reconciling positions. Keep the application open until it finishes.")
                event.ignore(); return
        try:
            backup_dir=APP_DATA_DIR/"automatic_backups"; backup_dir.mkdir(parents=True,exist_ok=True); target=backup_dir/f"autosave_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
                if Path(self.store.path).exists():z.write(self.store.path,'trading_journal.db')
                z.writestr('settings.json',json.dumps({k:self.settings.value(k) for k in self.settings.allKeys()},indent=2,default=str))
                for item in (APP_DATA_DIR/"imports").glob('*'):
                    if item.is_file():z.write(item,f"imports/{item.name}")
            old=sorted(backup_dir.glob('autosave_*.zip'),key=lambda p:p.stat().st_mtime,reverse=True)
            for item in old[10:]:item.unlink(missing_ok=True)
        except Exception as exc:
            try:self.store.log("WARNING","BACKUP",f"Automatic close backup failed: {exc}")
            except Exception:pass
        event.accept()

def main():
    app=QApplication(sys.argv); app.setApplicationName(APP_TITLE); app.setOrganizationName("MT5AutoTrader")
    win=MainWindow(); win.show(); sys.exit(app.exec())

if __name__=="__main__":main()
