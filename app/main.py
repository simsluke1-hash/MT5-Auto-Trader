from __future__ import annotations
import sys, threading, json, zipfile, shutil, time
from datetime import datetime, timezone
from pathlib import Path
import keyring
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QThread, QUrl, QSettings
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QFileDialog, QMessageBox, QDoubleSpinBox, QSpinBox,
    QComboBox, QPlainTextEdit, QFormLayout, QSlider, QLineEdit, QGridLayout,
    QScrollArea, QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QSizePolicy, QSpacerItem
)
from PySide6.QtGui import QDesktopServices, QPainter
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from connectors.ctrader import OAuthCallbackServer, build_authorize_url, exchange_code, DemoApiSession
from data.store import Store, APP_DATA_DIR
from app.update import check_for_update, download_and_launch_update
from app.market_state import quote_age_label, market_feed_label
from engine.backtest import run_backtest
from engine.risk import RiskSettings, adaptive_risk_pct

APP_TITLE = "MT5 Auto Trader"
APP_VERSION = "1.2.0"
WATCHLIST = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY")

DARK_STYLE = r"""
QMainWindow, QWidget { background:#080f1b; color:#e7eef8; font-family:'Segoe UI'; font-size:10pt; }
QFrame#sidebar { background:#091421; border-right:1px solid #1c3047; }
QFrame#topbar { background:#0b1726; border:1px solid #1b3048; border-radius:12px; }
QFrame#panel, QFrame#metric { background:#101e30; border:1px solid #20364f; border-radius:12px; }
QFrame#metric:hover, QFrame#panel:hover { border-color:#2a5276; }
QLabel#muted { color:#8fa4bd; }
QLabel#eyebrow { color:#8da4bd; font-size:9pt; font-weight:700; letter-spacing:1px; }
QLabel#pageTitle { color:#f4f8ff; font-size:23pt; font-weight:750; }
QLabel#metricValue { color:#f5f8fd; font-size:19pt; font-weight:700; }
QLabel#metricCaption { color:#8fa4bd; font-size:9pt; font-weight:700; letter-spacing:1px; }
QLabel#sectionTitle { color:#e7f0fc; font-size:11pt; font-weight:700; }
QLabel#accent { color:#19b8f5; font-weight:700; }
QLabel#positive { color:#35d49a; font-weight:700; }
QLabel#warning { color:#f1bd68; font-weight:700; }
QLabel#negative { color:#ff6875; font-weight:700; }
QPushButton { background:#14283e; border:1px solid #2b4662; border-radius:8px; padding:9px 14px; color:#eaf3ff; font-weight:600; }
QPushButton:hover { background:#1b3653; border-color:#2d91c5; }
QPushButton:disabled { color:#667b91; background:#101c2a; border-color:#1d2d40; }
QPushButton#primary { background:#087db5; border:1px solid #139bd9; color:white; }
QPushButton#primary:hover { background:#0a91d0; }
QPushButton#danger { background:#632b39; border:1px solid #a84657; color:#fff; }
QPushButton#nav { text-align:left; padding:12px 14px; background:transparent; border:1px solid transparent; color:#9db0c6; }
QPushButton#nav:hover { background:#11253a; color:#f3f8ff; }
QPushButton#nav[active="true"] { background:#10365a; border:1px solid #155b8d; color:#ffffff; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background:#0b1726; border:1px solid #29425e; border-radius:7px; padding:8px 10px; color:#edf5ff; selection-background-color:#087db5; }
QComboBox QAbstractItemView { background:#102033; color:#edf5ff; selection-background-color:#145783; }
QSlider::groove:horizontal { height:7px; background:#243a51; border-radius:3px; }
QSlider::handle:horizontal { background:#18b7f2; width:17px; margin:-5px 0; border-radius:8px; }
QPlainTextEdit { background:#091522; border:1px solid #20364f; border-radius:8px; padding:9px; color:#c8d7e8; }
QTableWidget { background:#0c1928; alternate-background-color:#102033; gridline-color:#1d3148; border:1px solid #20364f; border-radius:8px; selection-background-color:#164d73; }
QHeaderView::section { background:#14263a; color:#92a9c3; padding:10px; border:0; font-size:9pt; font-weight:700; }
QScrollArea { border:0; background:transparent; }
"""

class BrokerConnectWorker(QObject):
    status = Signal(str); authorize = Signal(str); finished = Signal(); quote = Signal(dict)
    def __init__(self, client_id, client_secret):
        super().__init__(); self.client_id=client_id; self.client_secret=client_secret
    def run(self):
        try:
            callback=OAuthCallbackServer(); callback.start()
            self.authorize.emit(build_authorize_url(self.client_id, "accounts"))
            self.status.emit("Waiting for cTrader permission in your browser…")
            code=callback.wait(180)
            self.status.emit("Permission received; exchanging authorisation code…")
            token=exchange_code(self.client_id,self.client_secret,code)
            keyring.set_password("MT5AutoTrader","ctrader_access_token",token["accessToken"])
            if token.get("refreshToken"):
                keyring.set_password("MT5AutoTrader","ctrader_refresh_token",token["refreshToken"])
            self.status.emit("Token stored securely. Connecting to cTrader demo…")
            self.session=DemoApiSession(self.client_id,self.client_secret,token["accessToken"],self.status.emit,self.quote.emit)
            self.session.start()
        except Exception as exc: self.status.emit("CONNECTION FAILED: " + str(exc))
        self.finished.emit()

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
        self.resize(1540, 960); self.setMinimumSize(1180, 760)
        self.store=Store(); self.settings=QSettings("MT5AutoTrader","MT5AutoTrader")
        self.broker_worker=None; self.broker_thread=None; self.ctrader_session=None
        self.price_points={sym:[] for sym in WATCHLIST}; self.price_baseline={}; self.session_baseline={}
        self.last_quote_persist={}; self.last_quote_log={}; self.last_quote_received={}; self.latest_quote_stamp={}
        self.chart_symbol="XAUUSD"; self.connected=False; self.account_id=None; self.nav_buttons=[]
        self.setStyleSheet(DARK_STYLE)
        self._build_shell()
        self._build_pages()
        self.log("INFO","SYSTEM",f"Version {APP_VERSION} started. Read-only cTrader demo market data; order execution is disabled.")
        self.log_timer=QTimer(self); self.log_timer.timeout.connect(self.refresh_log); self.log_timer.start(2500)
        self.chart_refresh_timer=QTimer(self); self.chart_refresh_timer.setSingleShot(True); self.chart_refresh_timer.setInterval(300); self.chart_refresh_timer.timeout.connect(self.refresh_price_chart)
        self.freshness_timer=QTimer(self); self.freshness_timer.timeout.connect(self.refresh_feed_state); self.freshness_timer.start(5000)
        self.restore_quotes()

    def panel(self, name="panel"):
        f=QFrame(); f.setObjectName(name); return f

    def _build_shell(self):
        root=QWidget(); self.setCentralWidget(root); row=QHBoxLayout(root); row.setContentsMargins(0,0,0,0); row.setSpacing(0)
        self.sidebar=self.panel("sidebar"); self.sidebar.setFixedWidth(205)
        sl=QVBoxLayout(self.sidebar); sl.setContentsMargins(13,18,13,18); sl.setSpacing(8)
        brand=QHBoxLayout(); mark=QLabel("↗"); mark.setObjectName("accent"); mark.setStyleSheet("font-size:28pt;font-weight:800")
        brandname=QLabel("MT5\nAUTO TRADER"); brandname.setStyleSheet("font-size:12pt;font-weight:800;letter-spacing:1px")
        brand.addWidget(mark); brand.addWidget(brandname); brand.addStretch(); sl.addLayout(brand)
        ver=QLabel(f"PROFESSIONAL TERMINAL  •  v{APP_VERSION}"); ver.setObjectName("muted"); ver.setStyleSheet("font-size:8pt;letter-spacing:.5px"); sl.addWidget(ver)
        sl.addSpacing(18)
        self.stack=QStackedWidget()
        nav_items=[("▦","Dashboard"),("⌁","Markets"),("⇄","cTrader connection"),("◈","Risk & settings"),("▤","Backtesting"),("◷","Activity log")]
        for idx,(icon,label) in enumerate(nav_items):
            b=QPushButton(f"{icon}    {label}"); b.setObjectName("nav"); b.setProperty("active",idx==0); b.clicked.connect(lambda checked=False,i=idx:self.navigate(i))
            self.nav_buttons.append(b); sl.addWidget(b)
        sl.addStretch()
        storage=QLabel("LOCAL DATA\nJournal & quotes stored on this PC"); storage.setObjectName("muted"); storage.setWordWrap(True); storage.setStyleSheet("padding:10px;background:#0d1c2b;border:1px solid #20364f;border-radius:8px")
        sl.addWidget(storage)
        row.addWidget(self.sidebar)
        content=QWidget(); cl=QVBoxLayout(content); cl.setContentsMargins(22,18,22,18); cl.setSpacing(15)
        top=self.panel("topbar"); th=QHBoxLayout(top); th.setContentsMargins(18,13,18,13)
        titles=QVBoxLayout(); self.page_title=QLabel("Overview"); self.page_title.setObjectName("pageTitle"); self.page_subtitle=QLabel("Your markets, connection health and risk controls at a glance."); self.page_subtitle.setObjectName("muted")
        titles.addWidget(self.page_title); titles.addWidget(self.page_subtitle); th.addLayout(titles); th.addStretch()
        self.connection_badge=QLabel("●  NOT CONNECTED"); self.connection_badge.setObjectName("warning"); self.connection_badge.setStyleSheet("padding:9px 12px;border:1px solid #6d5732;border-radius:8px;background:#241e17")
        th.addWidget(self.connection_badge)
        self.update_btn=QPushButton("Check updates"); self.update_btn.clicked.connect(self.check_updates); th.addWidget(self.update_btn)
        self.data_btn=QPushButton("Data folder"); self.data_btn.clicked.connect(self.open_data_folder); th.addWidget(self.data_btn)
        self.backup_btn=QPushButton("Back up"); self.backup_btn.clicked.connect(self.backup_data); th.addWidget(self.backup_btn)
        cl.addWidget(top); cl.addWidget(self.stack,1); row.addWidget(content,1)

    def navigate(self,index):
        self.stack.setCurrentIndex(index)
        for i,b in enumerate(self.nav_buttons):
            b.setProperty("active",i==index); b.style().unpolish(b); b.style().polish(b)
        titles=[("Overview","Your markets, connection health and risk controls at a glance."),("Markets","Quote monitor and saved price history for your watchlist."),("Broker connection","Secure read-only connection to your cTrader demo account."),("Risk & settings","Configure your risk ceiling and research settings."),("Backtesting","Run research backtests on imported historical OHLC data."),("Activity log","Application events, broker messages and diagnostics.")]
        self.page_title.setText(titles[index][0]); self.page_subtitle.setText(titles[index][1])

    def _build_pages(self):
        self.dashboard_page=self.dashboard_tab(); self.markets_page=self.markets_tab(); self.broker_page=self.broker_tab()
        self.settings_page=self.settings_tab(); self.backtest_page=self.backtest_tab(); self.journal_page=self.journal_tab()
        for page in (self.dashboard_page,self.markets_page,self.broker_page,self.settings_page,self.backtest_page,self.journal_page): self.stack.addWidget(page)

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
        metrics=QGridLayout(); metrics.setSpacing(11)
        self.metric_connection=MetricCard("Broker connection","Not connected","cTrader demo")
        self.metric_watch=MetricCard("Markets monitored","4","XAUUSD · EURUSD · GBPUSD · USDJPY")
        self.metric_quotes=MetricCard("Last market update","—","UTC timestamp of latest received quote")
        self.metric_mode=MetricCard("Trading mode","READ ONLY","Orders are disabled in this release")
        for i,m in enumerate((self.metric_connection,self.metric_watch,self.metric_quotes,self.metric_mode)): metrics.addWidget(m,0,i)
        l.addLayout(metrics)
        top=QHBoxLayout(); top.setSpacing(13)
        status,st=self._section("SYSTEM HEALTH","Connection and feed state are shown separately. Saved prices are never labelled live.")
        self.engine_status=QLabel("Waiting for cTrader demo connection"); self.engine_status.setStyleSheet("font-size:15pt;font-weight:700")
        self.feed_status=QLabel("No live feed yet. Last saved quotes will appear with their original timestamps."); self.feed_status.setObjectName("muted"); self.feed_status.setWordWrap(True)
        st.addWidget(self.engine_status); st.addWidget(self.feed_status)
        self.market_state=QLabel("WAITING FOR FEED"); self.market_state.setObjectName("warning"); st.addWidget(self.market_state)
        self.start_btn=QPushButton("DEMO ENGINE — NOT AVAILABLE"); self.start_btn.setEnabled(False); self.start_btn.setToolTip("Order execution is not implemented or enabled in this release.")
        st.addWidget(self.start_btn); top.addWidget(status,2)
        risk,rl=self._section("RISK SNAPSHOT","Your chosen risk slider is a hard maximum. Adaptive risk may only reduce it.")
        self.risk_preview=QLabel("MAXIMUM RISK  0.25%   •   EFFECTIVE RISK  NOT ACTIVE"); self.risk_preview.setStyleSheet("font-size:13pt;font-weight:700;color:#f1bd68"); rl.addWidget(self.risk_preview)
        self.risk_hint=QLabel("No strategy signal is running. Risk settings are not connected to order execution."); self.risk_hint.setObjectName("muted"); self.risk_hint.setWordWrap(True); rl.addWidget(self.risk_hint)
        risk.setMinimumWidth(300); top.addWidget(risk,1); l.addLayout(top)
        chart,cl=self._section("PRICE HISTORY","Sampled cTrader mid-price quotes. This is not an OHLC candlestick chart.")
        head=QHBoxLayout(); head.addStretch(); head.addWidget(QLabel("SYMBOL")); self.chart_selector=QComboBox(); self.chart_selector.addItems(WATCHLIST); self.chart_selector.currentTextChanged.connect(self.change_chart_symbol); head.addWidget(self.chart_selector)
        self.pips_label=QLabel("MOVE ACROSS SAVED SAMPLES  —"); self.pips_label.setObjectName("accent"); head.addWidget(self.pips_label); cl.addLayout(head)
        self.price_series=QLineSeries(); self.price_series.setName("Mid price"); self.price_chart=QChart(); self.price_chart.addSeries(self.price_series); self.price_chart.legend().hide(); self.price_chart.setBackgroundBrush(Qt.GlobalColor.transparent); self.price_chart.setTitle("Waiting for saved or live quotes")
        self.axis_x=QValueAxis(); self.axis_x.setTitleText("Quote samples"); self.axis_x.setLabelFormat("%d")
        self.axis_y=QValueAxis(); self.axis_y.setTitleText("Mid price"); self.axis_y.setLabelFormat("%.5f")
        self.price_chart.addAxis(self.axis_x,Qt.AlignmentFlag.AlignBottom); self.price_chart.addAxis(self.axis_y,Qt.AlignmentFlag.AlignLeft); self.price_series.attachAxis(self.axis_x); self.price_series.attachAxis(self.axis_y)
        self.chart_view=QChartView(self.price_chart); self.chart_view.setMinimumHeight(300); self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing); self.chart_view.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding); cl.addWidget(self.chart_view); l.addWidget(chart,2)
        bottom=QHBoxLayout(); bottom.setSpacing(13)
        watch,wl=self._section("MARKET WATCH","Bid, ask and spread from the latest known quote.")
        self.quote_table=self._make_quote_table(); wl.addWidget(self.quote_table); bottom.addWidget(watch,3)
        pos,pl=self._section("POSITIONS","The current API permission is accounts-only and this build does not retrieve positions.")
        pnote=QLabel("POSITION DATA UNAVAILABLE\n\nNo positions are being displayed because this application currently has read-only account and quote access. This is not a claim that the broker account has zero positions."); pnote.setObjectName("muted"); pnote.setWordWrap(True); pnote.setStyleSheet("padding:14px;background:#0b1726;border-radius:8px")
        pl.addWidget(pnote); pl.addStretch(); bottom.addWidget(pos,2); l.addLayout(bottom)
        return self._scroll_page(w)

    def _make_quote_table(self):
        table=QTableWidget(4,5); table.setHorizontalHeaderLabels(["SYMBOL","BID","ASK","SPREAD","LAST QUOTE (UTC)"])
        table.verticalHeader().setVisible(False); table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); table.setAlternatingRowColors(True); table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); table.setMinimumHeight(190)
        self.quote_cells={}
        for row,sym in enumerate(WATCHLIST):
            vals=[sym,"—","—","—","No saved quote"]
            for col,val in enumerate(vals):
                item=QTableWidgetItem(val)
                if col==0: item.setTextAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
                else: item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row,col,item)
            self.quote_cells[sym]=[table.item(row,c) for c in range(1,5)]
        table.setFixedHeight(190)
        return table

    def markets_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("WATCHLIST","Live quotes update when cTrader sends a spot event. During market closure the last quote remains visible and is labelled stale.")
        self.market_table=QTableWidget(4,6); self.market_table.setHorizontalHeaderLabels(["INSTRUMENT","BID","ASK","SPREAD","MID","QUOTE AGE"])
        self.market_table.verticalHeader().setVisible(False); self.market_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); self.market_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection); self.market_table.setAlternatingRowColors(True); self.market_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.market_cells={}
        for row,sym in enumerate(WATCHLIST):
            for col,val in enumerate([sym,"—","—","—","—","No quote"]): self.market_table.setItem(row,col,QTableWidgetItem(val))
            self.market_cells[sym]=[self.market_table.item(row,c) for c in range(1,6)]
        pl.addWidget(self.market_table); l.addWidget(p)
        chart,cl=self._section("SELECTED MARKET","Switch instruments on the Overview page to change the price-history chart.")
        cl.addWidget(QLabel("Chart data is a persisted sampled mid-price trace. OHLC history and candlestick rendering are not included in this release.")); l.addWidget(chart); l.addStretch()
        return self._scroll_page(w)

    def restore_quotes(self):
        try:
            for sym in WATCHLIST:
                rows=self.store.recent_quotes(sym,limit=600)
                self.price_points[sym]=[float(row[1]) for row in rows if row[1] is not None]
                latest=self.store.latest_quote(sym)
                if latest:
                    stamp,bid,ask=latest; self.latest_quote_stamp[sym]=stamp
                    self._set_quote_values(sym,bid,ask,stamp,"SAVED")
            self.refresh_price_chart(); self.refresh_feed_state()
        except Exception as exc: self.log("WARNING","DATA",f"Could not restore quote history: {exc}")

    def _set_quote_values(self,symbol,bid,ask,stamp,source):
        fmt=lambda x: "—" if x is None else (f"{x:.2f}" if symbol=="XAUUSD" else (f"{x:.3f}" if symbol=="USDJPY" else f"{x:.5f}"))
        spread=(ask-bid) if bid is not None and ask is not None else None
        mid=(ask+bid)/2 if bid is not None and ask is not None else (bid if bid is not None else ask)
        vals=[fmt(bid),fmt(ask),fmt(spread),f"{stamp.replace('T',' ')[:19]} • {source}" if stamp else "No quote"]
        if hasattr(self,"quote_cells") and symbol in self.quote_cells:
            for item,val in zip(self.quote_cells[symbol],vals): item.setText(val)
        if hasattr(self,"market_cells") and symbol in self.market_cells:
            mvals=[fmt(bid),fmt(ask),fmt(spread),fmt(mid),self._quote_age(stamp)]
            for item,val in zip(self.market_cells[symbol],mvals): item.setText(val)

    @staticmethod
    def _quote_age(stamp):
        try:
            return quote_age_label(stamp)
        except Exception:
            return "Unknown"

    def refresh_feed_state(self):
        now_mono=time.monotonic()
        fresh=[symbol for symbol,received in self.last_quote_received.items() if now_mono-received<90]
        saved=[symbol for symbol in WATCHLIST if symbol in self.latest_quote_stamp]
        label=market_feed_label(bool(fresh),bool(saved),datetime.now(timezone.utc))
        self.market_state.setText(label)
        self.market_state.setObjectName("positive" if fresh else "warning")
        if fresh:
            self.feed_status.setText("Fresh cTrader spot events received for: " + ", ".join(sorted(fresh)) + ". Other instruments may retain older quotes.")
            self.metric_quotes.set_value(datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
            self.metric_quotes.set_hint("Most recent event received in this session")
        elif saved:
            newest=max(self.latest_quote_stamp.values())
            self.feed_status.setText(f"Saved quotes retained. Latest stored quote: {newest.replace('T',' ')[:19]} UTC. These prices are not live.")
            self.metric_quotes.set_value(self._quote_age(newest))
            self.metric_quotes.set_hint("Age of newest saved quote — not a live update")
        else:
            self.feed_status.setText("No current or saved quote data is available.")
            self.metric_quotes.set_value("—")
            self.metric_quotes.set_hint("No quote received yet")
        self.market_state.style().unpolish(self.market_state)
        self.market_state.style().polish(self.market_state)

    def broker_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("cTRADER OPEN API","Connect using your approved cTrader Open API application. This release requests accounts-only permission.")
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
        self.broker_status=QLabel("Not connected. No orders can be placed from this release."); self.broker_status.setWordWrap(True); self.broker_status.setObjectName("muted"); pl.addWidget(self.broker_status); l.addWidget(p)
        sec,sl=self._section("SECURITY & PERMISSIONS","Credentials and OAuth tokens are stored in Windows Credential Manager. The Client Secret is never written to the app database or backup.")
        sl.addWidget(QLabel("The current authorisation scope is accounts-only. Market quotes are read-only. Trading permissions, order submission, modification and closure are not implemented.")); l.addWidget(sec); l.addStretch()
        return self._scroll_page(w)

    def settings_tab(self):
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(2,2,8,12); l.setSpacing(13)
        p,pl=self._section("MARKET CONFIGURATION","Choose which instruments and timeframe you intend to research. These settings do not trigger trades.")
        f=QFormLayout(); self.symbols=QComboBox(); self.symbols.addItems(["XAUUSD, EURUSD, GBPUSD, USDJPY","XAUUSD, EURUSD","XAUUSD only"])
        self.tf=QComboBox(); self.tf.addItems(["M5 — fast (recommended)","M1 — very fast / noisy","M15 — slower"])
        f.addRow("Watchlist",self.symbols); f.addRow("Research timeframe",self.tf); pl.addLayout(f); l.addWidget(p)
        rp,rpl=self._section("RISK CEILING","Adaptive risk logic can reduce the ceiling but can never increase it.")
        self.risk_slider=QSlider(Qt.Orientation.Horizontal); self.risk_slider.setRange(1,20); self.risk_slider.setValue(5); self.risk_slider.setTickInterval(1); self.risk_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.risk_value=QLabel("0.25% maximum risk per trade"); self.risk_value.setStyleSheet("font-size:17pt;font-weight:700;color:#18b7f2"); self.risk_slider.valueChanged.connect(self.update_risk_display)
        rpl.addWidget(self.risk_value); rpl.addWidget(self.risk_slider); rpl.addWidget(QLabel("Allowed range: 0.05%–1.00%, in 0.05% increments.")); l.addWidget(rp)
        limits,ll=self._section("ACCOUNT PROTECTION LIMITS","Saved for the future execution milestone; not currently enforced against broker orders.")
        lf=QFormLayout(); self.daily_loss=QDoubleSpinBox(); self.daily_loss.setRange(.1,3); self.daily_loss.setSingleStep(.1); self.daily_loss.setValue(1.0); self.daily_loss.setSuffix(" %")
        self.max_positions=QSpinBox(); self.max_positions.setRange(1,3); self.max_positions.setValue(1)
        self.max_trades=QSpinBox(); self.max_trades.setRange(1,20); self.max_trades.setValue(8)
        lf.addRow("Daily equity loss stop",self.daily_loss); lf.addRow("Maximum simultaneous positions",self.max_positions); lf.addRow("Maximum trades per day",self.max_trades); ll.addLayout(lf)
        b=QPushButton("Validate and save settings"); b.setObjectName("primary"); b.clicked.connect(self.validate_risk); ll.addWidget(b); l.addWidget(limits)
        self.risk_slider.setValue(int(self.settings.value("risk_slider",5))); self.daily_loss.setValue(float(self.settings.value("daily_loss",1.0)))
        self.max_positions.setValue(int(self.settings.value("max_positions",1))); self.max_trades.setValue(int(self.settings.value("max_trades",8)))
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
        cid=self.client_id.text().strip(); secret=self.client_secret.text().strip()
        if not cid or not secret: QMessageBox.warning(self,"Missing API credentials","Enter your cTrader Client ID and Client Secret."); return
        try:
            keyring.set_password("MT5AutoTrader","ctrader_client_id",cid); keyring.set_password("MT5AutoTrader","ctrader_client_secret",secret)
        except Exception as e: QMessageBox.critical(self,"Secure storage unavailable",f"Windows Credential Manager could not store the credentials: {e}"); return
        self.connect_btn.setEnabled(False); self.broker_status.setText("Preparing secure cTrader authorisation…")
        self.broker_thread=QThread(self); self.broker_worker=BrokerConnectWorker(cid,secret); self.broker_worker.moveToThread(self.broker_thread)
        self.broker_thread.started.connect(self.broker_worker.run); self.broker_worker.status.connect(self.on_broker_status); self.broker_worker.quote.connect(self.on_market_quote)
        self.broker_worker.authorize.connect(lambda url:QDesktopServices.openUrl(QUrl(url)))
        self.broker_worker.finished.connect(lambda:self.connect_btn.setEnabled(True)); self.broker_worker.finished.connect(self.broker_thread.quit); self.broker_thread.start()

    def on_broker_status(self,message):
        self.broker_status.setText(message)
        if "CONNECTED — cTrader DEMO account" in message:
            self.connected=True; self.connection_badge.setText("●  DEMO CONNECTED"); self.connection_badge.setObjectName("positive")
            self.metric_connection.set_value("Connected"); self.metric_connection.set_hint("cTrader demo account authenticated")
            self.engine_status.setText("cTrader demo account authenticated")
            self.log("INFO","BROKER",message)
        elif message.startswith(("DISCONNECTED","CONNECTION FAILED","ERROR")):
            self.connected=False; self.connection_badge.setText("●  DISCONNECTED"); self.connection_badge.setObjectName("negative")
            self.metric_connection.set_value("Disconnected"); self.metric_connection.set_hint("Saved quotes remain available")
            self.engine_status.setText("Broker connection unavailable")
            self.log("ERROR","BROKER",message)
        elif message.startswith("Live price subscription"):
            self.engine_status.setText("Account connected · waiting for market ticks"); self.log("INFO","MARKET DATA",message)
        else:self.log("INFO","BROKER",message)
        self.connection_badge.style().unpolish(self.connection_badge); self.connection_badge.style().polish(self.connection_badge)

    def on_market_quote(self,quote):
        symbol=quote.get("symbol")
        if symbol not in WATCHLIST:return
        bid=quote.get("bid"); ask=quote.get("ask"); event_ts=quote.get("timestamp")
        try: stamp=datetime.fromtimestamp(float(event_ts)/1000,timezone.utc).isoformat(timespec="milliseconds") if event_ts else datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        except (TypeError,ValueError,OSError): stamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self.latest_quote_stamp[symbol]=stamp; self.last_quote_received[symbol]=time.monotonic()
        self._set_quote_values(symbol,bid,ask,stamp,"FEED")
        self.engine_status.setText("cTrader connected · receiving fresh market ticks")
        now=time.monotonic()
        if now-self.last_quote_persist.get(symbol,0)>=1.0:
            try:self.store.save_quote(symbol,bid,ask,stamp); self.last_quote_persist[symbol]=now
            except Exception as exc:self.log("ERROR","DATA",f"Could not persist quote: {exc}")
        if bid is not None and ask is not None:
            mid=(bid+ask)/2; points=self.price_points.setdefault(symbol,[]); points.append(mid)
            if len(points)>600:del points[:-600]
            if symbol not in self.session_baseline:self.session_baseline[symbol]=mid
            if symbol==self.chart_symbol and not self.chart_refresh_timer.isActive():self.chart_refresh_timer.start()
        if now-self.last_quote_log.get(symbol,0)>=10:
            self.log("DEBUG","QUOTE",f"{symbol} bid={bid} ask={ask}"); self.last_quote_log[symbol]=now
        self.refresh_feed_state()

    def change_chart_symbol(self,symbol):self.chart_symbol=symbol; self.refresh_price_chart()

    def refresh_price_chart(self):
        points=self.price_points.get(self.chart_symbol,[]); self.price_series.clear()
        for i,price in enumerate(points):self.price_series.append(i,price)
        if points:
            low=min(points); high=max(points); pad=max((high-low)*.12,abs(high)*.00002)
            self.axis_x.setRange(0,max(10,len(points)-1)); self.axis_y.setRange(low-pad,high+pad)
            fresh=self.chart_symbol in self.last_quote_received and time.monotonic()-self.last_quote_received[self.chart_symbol]<90
            self.price_chart.setTitle(f"{self.chart_symbol} · {'live' if fresh else 'last saved'} sampled mid-price")
            baseline=self.session_baseline.get(self.chart_symbol,points[0]); delta=points[-1]-baseline
            pip_size=.01 if self.chart_symbol.endswith("JPY") or self.chart_symbol=="XAUUSD" else .0001
            units=delta/pip_size; unit="points" if self.chart_symbol=="XAUUSD" else "pips"
            self.pips_label.setText(f"MOVE ACROSS SAMPLES  {units:+.1f} {unit}")
        else:self.price_chart.setTitle(f"{self.chart_symbol} · waiting for quotes"); self.pips_label.setText("MOVE ACROSS SAMPLES  —")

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
        ceiling=value*.05; self.risk_value.setText(f"{ceiling:.2f}% maximum risk per trade")
        eff,reason=adaptive_risk_pct(ceiling,confidence=.72,volatility_ratio=1.0,recent_trade_returns=[])
        self.risk_preview.setText(f"MAXIMUM RISK  {ceiling:.2f}%   •   EXAMPLE SCALED RISK  {eff:.2f}%")
        self.risk_hint.setText(f"Illustrative rules-based scaling only: {reason}. No live strategy signal or order execution is active.")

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
            self.settings.setValue("timeframe_index",self.tf.currentIndex()); self.settings.setValue("watchlist_index",self.symbols.currentIndex())
            self.log("INFO","RISK",f"Validated settings: risk ceiling={ceiling:.2f}%, daily stop={settings.max_daily_loss_pct:.2f}%, max positions={settings.max_open_positions}, max trades={settings.max_trades_per_day}.")
            QMessageBox.information(self,"Settings saved",f"Risk ceiling: {ceiling:.2f}%\nDaily loss stop: {settings.max_daily_loss_pct:.2f}%\n\nSettings saved. They are not connected to broker execution in this release.")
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
