from __future__ import annotations
import sys
import threading
import keyring
import json, zipfile, shutil, time
from datetime import datetime, timezone
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QThread, QUrl, QSettings
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFrame, QFileDialog, QMessageBox, QDoubleSpinBox, QSpinBox,
    QComboBox, QPlainTextEdit, QTabWidget, QFormLayout, QSlider, QGroupBox, QLineEdit, QGridLayout, QScrollArea)
from PySide6.QtGui import QDesktopServices, QPainter
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from connectors.ctrader import OAuthCallbackServer, build_authorize_url, exchange_code, DemoApiSession
from data.store import Store, APP_DATA_DIR
from app.update import check_for_update, download_and_launch_update
from engine.backtest import run_backtest
from engine.risk import RiskSettings, adaptive_risk_pct

APP_TITLE = "MT5 Auto Trader"
APP_VERSION = "1.1.0"

class BrokerConnectWorker(QObject):
    status = Signal(str)
    authorize = Signal(str)
    finished = Signal()
    quote = Signal(dict)
    def __init__(self, client_id, client_secret):
        super().__init__(); self.client_id=client_id; self.client_secret=client_secret
    def run(self):
        try:
            callback=OAuthCallbackServer(); callback.start()
            self.authorize.emit(build_authorize_url(self.client_id, "accounts"))
            self.status.emit("Waiting for cTrader permission in your browser…")
            code=callback.wait(180)
            self.status.emit("Permission received; securely exchanging authorisation code…")
            token=exchange_code(self.client_id,self.client_secret,code)
            keyring.set_password("MT5AutoTrader","ctrader_access_token",token["accessToken"])
            if token.get("refreshToken"):
                keyring.set_password("MT5AutoTrader","ctrader_refresh_token",token["refreshToken"])
            self.status.emit("Token stored in Windows Credential Manager. Connecting to demo…")
            self.session=DemoApiSession(self.client_id,self.client_secret,token["accessToken"],self.status.emit,self.quote.emit)
            self.session.start()
        except Exception as exc:
            self.status.emit("CONNECTION FAILED: " + str(exc))
        self.finished.emit()

class Metric(QFrame):
    def __init__(self, label, value):
        super().__init__(); self.setObjectName("metric")
        layout=QVBoxLayout(self); layout.setContentsMargins(16,12,16,12)
        self.caption=QLabel(label); self.caption.setObjectName("muted")
        self.value=QLabel(value); self.value.setObjectName("metricValue")
        layout.addWidget(self.caption); layout.addWidget(self.value)
    def set_value(self,value): self.value.setText(value)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle(f"{APP_TITLE} — Professional Demo Terminal"); self.resize(1440,960); self.setMinimumSize(1180,780)
        self.store=Store(); self.running=False; self.broker_worker=None; self.broker_thread=None; self.ctrader_session=None
        self.settings=QSettings("MT5AutoTrader", "MT5AutoTrader")
        self.price_points={sym: [] for sym in ("XAUUSD","EURUSD","GBPUSD","USDJPY")}
        self.price_baseline={}; self.session_baseline={}; self.last_quote_persist={}; self.last_quote_log={}; self.chart_symbol="XAUUSD"
        self.setStyleSheet("""
        QMainWindow,QWidget{background:#0b1220;color:#e6edf7;font-family:'Segoe UI';font-size:10pt}
        QFrame#panel,QFrame#metric,QGroupBox{background:#111c2d;border:1px solid #26364d;border-radius:12px}
        QLabel#muted{color:#91a2b9} QLabel#metricValue{font-size:19pt;font-weight:650;color:#f4f7fb}
        QLabel#sectionTitle{font-size:11pt;font-weight:700;color:#dbe7f6;letter-spacing:1px}
        QLabel#positive{color:#4bd3a0;font-weight:700} QLabel#warning{color:#f2bd67;font-weight:700}
        QPushButton{background:#1b2b42;border:1px solid #344a67;border-radius:8px;padding:10px 16px;color:#edf4ff}
        QPushButton:hover{background:#263d5c;border-color:#52739c} QPushButton:disabled{color:#718198;background:#172235}
        QPushButton#start{background:#087f5b;border:1px solid #159b70;font-weight:700}
        QPushButton#start:hover{background:#0a956a} QPushButton#stop{background:#8c343b;border:0;font-weight:700}
        QPlainTextEdit{background:#0d1726;border:1px solid #26364d;border-radius:7px;padding:7px}
        QDoubleSpinBox,QSpinBox,QComboBox,QLineEdit{background:#0d1726;padding:8px;border:1px solid #34465b;border-radius:7px;color:#e6edf7}
        QSlider::groove:horizontal{height:8px;background:#34465b;border-radius:4px}
        QSlider::handle:horizontal{background:#4bd3a0;width:18px;margin:-6px 0;border-radius:9px}
        QTabWidget::pane{border:1px solid #26364d;border-radius:10px;top:-1px}
        QTabBar::tab{background:#111c2d;padding:12px 20px;margin-right:4px;border-top-left-radius:7px;border-top-right-radius:7px;color:#9eb0c8}
        QTabBar::tab:selected{background:#20344f;color:#ffffff}
        QHeaderView::section{background:#17263a;color:#9fb3cc;padding:9px;border:0;font-weight:700}
        QScrollArea{border:0;background:transparent}
        """)
        root=QWidget(); self.setCentralWidget(root); outer=QVBoxLayout(root); outer.setContentsMargins(22,18,22,18); outer.setSpacing(13)
        header=QHBoxLayout(); brand=QVBoxLayout(); title=QLabel(f"{APP_TITLE}  v{APP_VERSION}"); title.setStyleSheet("font-size:23pt;font-weight:700")
        sub=QLabel("FAST-MARKET RESEARCH • ADAPTIVE RISK • DEMO-FIRST EXECUTION"); sub.setObjectName("muted")
        brand.addWidget(title); brand.addWidget(sub); header.addLayout(brand); header.addStretch()
        self.mode=QLabel("DEMO / PAPER BUILD • LIVE TRADING DISABLED"); self.mode.setStyleSheet("color:#f0bd62;font-weight:600;border:1px solid #806338;padding:8px;border-radius:6px")
        header.addWidget(self.mode)
        self.update_btn=QPushButton("UPDATE"); self.update_btn.setToolTip("Check for and securely install the latest published release"); self.update_btn.clicked.connect(self.check_updates); header.addWidget(self.update_btn)
        self.data_btn=QPushButton("DATA FOLDER"); self.data_btn.setToolTip("Open your persistent application data folder"); self.data_btn.clicked.connect(self.open_data_folder); header.addWidget(self.data_btn)
        self.backup_btn=QPushButton("BACKUP"); self.backup_btn.setToolTip("Create a portable backup of your journal, settings and imports"); self.backup_btn.clicked.connect(self.backup_data); header.addWidget(self.backup_btn)
        outer.addLayout(header)
        metrics=QHBoxLayout(); self.metrics=[]
        for name,val in [("BROKER","Not connected"),("WATCHLIST","XAUUSD • EURUSD • GBPUSD • USDJPY"),("OPEN POSITIONS","0"),("SESSION P/L","—")]:
            m=Metric(name,val); metrics.addWidget(m); self.metrics.append(m)
        outer.addLayout(metrics)
        self.tabs=QTabWidget(); outer.addWidget(self.tabs)
        self.tabs.addTab(self.dashboard_tab(),"Dashboard"); self.tabs.addTab(self.broker_tab(),"cTrader connection"); self.tabs.addTab(self.settings_tab(),"Trading & risk")
        self.tabs.addTab(self.backtest_tab(),"Backtesting"); self.tabs.addTab(self.journal_tab(),"Activity log")
        self.log("INFO","SYSTEM",f"Build {APP_VERSION} started. Persistent local data, native price chart and read-only market quotes; order execution remains disabled.")
        self.timer=QTimer(self); self.timer.timeout.connect(self.refresh_log); self.timer.start(1500)
        self.chart_refresh_timer=QTimer(self); self.chart_refresh_timer.setSingleShot(True); self.chart_refresh_timer.setInterval(350); self.chart_refresh_timer.timeout.connect(self.refresh_price_chart)

    def panel(self):
        f=QFrame(); f.setObjectName("panel"); return f

    def dashboard_tab(self):
        shell=QWidget(); outer=QVBoxLayout(shell); outer.setContentsMargins(10,10,10,10)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        w=QWidget(); l=QVBoxLayout(w); l.setContentsMargins(4,4,4,12); l.setSpacing(12)
        top=QHBoxLayout()
        p=self.panel(); pl=QVBoxLayout(p); pl.setContentsMargins(20,18,20,18); pl.setSpacing(8)
        title=QLabel("SYSTEM STATUS"); title.setObjectName("sectionTitle"); pl.addWidget(title)
        self.engine_status=QLabel("WAITING FOR DEMO CONNECTION"); self.engine_status.setStyleSheet("font-size:16pt;font-weight:700")
        pl.addWidget(self.engine_status)
        self.feed_status=QLabel("No current quote stream. Historical quotes will remain visible when available."); self.feed_status.setObjectName("muted"); pl.addWidget(self.feed_status)
        top.addWidget(p,2)
        p2=self.panel(); q=QVBoxLayout(p2); q.setContentsMargins(20,18,20,18); q.setSpacing(10)
        title=QLabel("ENGINE CONTROL"); title.setObjectName("sectionTitle"); q.addWidget(title)
        self.start_btn=QPushButton("START DEMO ENGINE"); self.start_btn.setObjectName("start"); self.start_btn.setEnabled(False)
        self.start_btn.setToolTip("Demo execution remains disabled until order-state reconciliation and risk safeguards are implemented.")
        q.addWidget(self.start_btn); q.addWidget(QLabel("Execution is locked in this release. Market data is read-only."))
        top.addWidget(p2,1); l.addLayout(top)

        risk=self.panel(); rl=QVBoxLayout(risk); rl.setContentsMargins(20,16,20,16)
        rt=QLabel("RISK CONTROL"); rt.setObjectName("sectionTitle"); rl.addWidget(rt)
        self.risk_preview=QLabel("MAXIMUM RISK  0.25%     •     EFFECTIVE RISK  AWAITING SIGNAL")
        self.risk_preview.setStyleSheet("font-size:13pt;font-weight:700;color:#f2c777"); rl.addWidget(self.risk_preview)
        note=QLabel("Your risk setting is a hard ceiling. Adaptive controls may reduce risk; they cannot increase it."); note.setObjectName("muted"); rl.addWidget(note); l.addWidget(risk)

        quote_panel=self.panel(); ql=QVBoxLayout(quote_panel); ql.setContentsMargins(18,16,18,16); ql.setSpacing(9)
        quote_head=QHBoxLayout(); qt=QLabel("MARKET WATCH"); qt.setObjectName("sectionTitle"); quote_head.addWidget(qt); quote_head.addStretch()
        self.market_state=QLabel("WAITING FOR FEED"); self.market_state.setObjectName("warning"); quote_head.addWidget(self.market_state); ql.addLayout(quote_head)
        grid=QGridLayout(); grid.setHorizontalSpacing(20); grid.setVerticalSpacing(10)
        headers=("INSTRUMENT","BID","ASK","SPREAD","LAST QUOTE (UTC)")
        for col,name in enumerate(headers):
            label=QLabel(name); label.setObjectName("muted"); label.setStyleSheet("font-size:9pt;font-weight:700"); grid.addWidget(label,0,col)
        self.quote_labels={}; self.quote_time_labels={}
        for row,sym in enumerate(("XAUUSD","EURUSD","GBPUSD","USDJPY"),1):
            name=QLabel(sym); name.setStyleSheet("font-weight:700;color:#eaf2fc")
            bid=QLabel("—"); ask=QLabel("—"); spread=QLabel("—"); stamp=QLabel("No saved quote"); stamp.setObjectName("muted")
            for col,label in enumerate((name,bid,ask,spread,stamp)): grid.addWidget(label,row,col)
            self.quote_labels[sym]=[bid,ask,spread]; self.quote_time_labels[sym]=stamp
        ql.addLayout(grid); l.addWidget(quote_panel)

        chart_panel=self.panel(); cl=QVBoxLayout(chart_panel); cl.setContentsMargins(18,16,18,16); cl.setSpacing(10)
        chart_head=QHBoxLayout(); ct=QLabel("PRICE CHART"); ct.setObjectName("sectionTitle"); chart_head.addWidget(ct)
        chart_head.addStretch(); chart_head.addWidget(QLabel("INSTRUMENT"))
        self.chart_selector=QComboBox(); self.chart_selector.addItems(["XAUUSD","EURUSD","GBPUSD","USDJPY"]); self.chart_selector.currentTextChanged.connect(self.change_chart_symbol); chart_head.addWidget(self.chart_selector)
        self.pips_label=QLabel("SESSION MOVE  —"); self.pips_label.setObjectName("positive"); chart_head.addWidget(self.pips_label); cl.addLayout(chart_head)
        self.price_series=QLineSeries(); self.price_series.setName("Mid price")
        self.price_chart=QChart(); self.price_chart.addSeries(self.price_series); self.price_chart.setTitle("Waiting for market data"); self.price_chart.legend().hide(); self.price_chart.setBackgroundBrush(Qt.GlobalColor.transparent)
        self.axis_x=QValueAxis(); self.axis_x.setTitleText("Quote samples"); self.axis_x.setLabelFormat("%d")
        self.axis_y=QValueAxis(); self.axis_y.setTitleText("Mid price"); self.axis_y.setLabelFormat("%.5f")
        self.price_chart.addAxis(self.axis_x,Qt.AlignmentFlag.AlignBottom); self.price_chart.addAxis(self.axis_y,Qt.AlignmentFlag.AlignLeft); self.price_series.attachAxis(self.axis_x); self.price_series.attachAxis(self.axis_y)
        self.chart_view=QChartView(self.price_chart); self.chart_view.setMinimumHeight(340); self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        cl.addWidget(self.chart_view); l.addWidget(chart_panel,2)

        foot=QHBoxLayout()
        data_card=self.panel(); dl=QVBoxLayout(data_card); dl.setContentsMargins(18,14,18,14)
        dtitle=QLabel("DATA & STORAGE"); dtitle.setObjectName("sectionTitle"); dl.addWidget(dtitle)
        dl.addWidget(QLabel("Journal, quote history, settings and imports are stored separately from the application installation."))
        foot.addWidget(data_card,2)
        activity=self.panel(); al=QVBoxLayout(activity); al.setContentsMargins(18,14,18,14)
        at=QLabel("RECENT ACTIVITY"); at.setObjectName("sectionTitle"); al.addWidget(at)
        self.events=QPlainTextEdit(); self.events.setReadOnly(True); self.events.setMaximumBlockCount(120); self.events.setMinimumHeight(110); al.addWidget(self.events)
        foot.addWidget(activity,3); l.addLayout(foot)

        # Restore the last saved quotes and chart trace. They are marked as saved/stale,
        # never represented as live prices until a fresh cTrader spot event arrives.
        try:
            for sym in self.price_points:
                rows=self.store.recent_quotes(sym,limit=500)
                self.price_points[sym]=[float(row[1]) for row in rows if row[1] is not None]
                if self.price_points[sym]:
                    self.price_baseline[sym]=self.price_points[sym][0]
                    latest=self.store.latest_quote(sym)
                    if latest:
                        stamp,bid,ask=latest
                        if bid is not None: self.quote_labels[sym][0].setText(f"{bid:.5f}" if sym!="XAUUSD" else f"{bid:.2f}")
                        if ask is not None: self.quote_labels[sym][1].setText(f"{ask:.5f}" if sym!="XAUUSD" else f"{ask:.2f}")
                        if bid is not None and ask is not None:
                            sp=ask-bid; self.quote_labels[sym][2].setText(f"{sp:.5f}" if sym!="XAUUSD" else f"{sp:.2f}")
                        self.quote_time_labels[sym].setText(stamp.replace("T"," ")[:19]+" • SAVED")
            self.market_state.setText("SAVED QUOTES • WAITING FOR LIVE FEED")
            self.market_state.setObjectName("warning")
            self.refresh_price_chart()
        except Exception as exc: self.log("WARNING","DATA",f"Could not restore chart history: {exc}")
        scroll.setWidget(w); outer.addWidget(scroll); return shell

    def broker_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        p=self.panel(); form=QFormLayout(p)
        self.client_id=QLineEdit(); self.client_id.setPlaceholderText("Paste cTrader Open API Client ID")
        self.client_secret=QLineEdit(); self.client_secret.setEchoMode(QLineEdit.EchoMode.Password); self.client_secret.setPlaceholderText("Paste cTrader Open API Client Secret")
        try:
            saved_id=keyring.get_password("MT5AutoTrader","ctrader_client_id")
            saved_secret=keyring.get_password("MT5AutoTrader","ctrader_client_secret")
            if saved_id: self.client_id.setText(saved_id)
            if saved_secret: self.client_secret.setText(saved_secret)
        except Exception: pass
        form.addRow("Client ID",self.client_id); form.addRow("Client Secret",self.client_secret)
        l.addWidget(p)
        redirect=self.panel(); rl=QVBoxLayout(redirect); rl.setContentsMargins(16,14,16,14)
        rl.addWidget(QLabel("Redirect URI — add this exact address to your approved cTrader Open API application:"))
        uri=QLabel("http://127.0.0.1:8765/callback"); uri.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); uri.setStyleSheet("font-weight:700;color:#62c99e")
        rl.addWidget(uri); l.addWidget(redirect)
        self.connect_btn=QPushButton("AUTHORISE cTRADER DEMO ACCOUNT"); self.connect_btn.setObjectName("start"); self.connect_btn.clicked.connect(self.connect_ctrader); l.addWidget(self.connect_btn)
        self.broker_status=QLabel("Not connected. Demo-only connection; no orders can be placed from this build."); self.broker_status.setWordWrap(True); self.broker_status.setStyleSheet("padding:12px;background:#19222e;border:1px solid #293647;border-radius:8px")
        l.addWidget(self.broker_status)
        note=QLabel("Use the Client ID and Client Secret from your cTrader Open API app. The app opens cTrader's own authorisation page; sign in there and grant account access. Credentials and tokens are stored locally in Windows Credential Manager. Never paste secrets into chat.\n\nThis first connection requests the 'accounts' permission only. It cannot submit, modify or close trades. Trading permission and execution will be added only after the demo feed, sizing, stop-loss enforcement and order reconciliation have been tested.")
        note.setWordWrap(True); note.setObjectName("muted"); l.addWidget(note); l.addStretch(); return w

    def connect_ctrader(self):
        cid=self.client_id.text().strip(); secret=self.client_secret.text().strip()
        if not cid or not secret:
            QMessageBox.warning(self,"Missing API credentials","Enter the Client ID and Client Secret from your cTrader Open API application."); return
        try:
            keyring.set_password("MT5AutoTrader","ctrader_client_id",cid)
            keyring.set_password("MT5AutoTrader","ctrader_client_secret",secret)
        except Exception as e:
            QMessageBox.critical(self,"Secure storage unavailable",f"Windows Credential Manager could not store the credentials: {e}"); return
        self.connect_btn.setEnabled(False); self.broker_status.setText("Preparing secure cTrader authorisation…")
        self.broker_thread=QThread(self); self.broker_worker=BrokerConnectWorker(cid,secret); self.broker_worker.moveToThread(self.broker_thread)
        self.broker_thread.started.connect(self.broker_worker.run)
        self.broker_worker.status.connect(self.on_broker_status)
        self.broker_worker.quote.connect(self.on_market_quote)
        self.broker_worker.authorize.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.broker_worker.finished.connect(lambda: self.connect_btn.setEnabled(True))
        self.broker_worker.finished.connect(self.broker_thread.quit)
        self.broker_thread.start()

    def on_broker_status(self, message):
        self.broker_status.setText(message)
        if "CONNECTED — cTrader DEMO account" in message:
            self.metrics[0].set_value("Demo connected")
            self.engine_status.setText("CONNECTED — read-only demo feed initialising")
            self.log("INFO", "BROKER", message)
        elif message.startswith("DISCONNECTED") or message.startswith("CONNECTION FAILED") or message.startswith("ERROR"):
            self.metrics[0].set_value("Not connected")
            self.engine_status.setText("DISCONNECTED — LAST SAVED QUOTES RETAINED")
            self.market_state.setText("DISCONNECTED • SAVED QUOTES ONLY")
            self.feed_status.setText("No live feed. Displayed prices, if present, are the last saved quotes and may be stale.")
            self.log("ERROR", "BROKER", message)
        elif message.startswith("Live price subscription"):
            self.engine_status.setText("CONNECTED — waiting for first demo quotes")
            self.log("INFO", "MARKET DATA", message)
        else:
            self.log("INFO", "BROKER", message)

    def on_market_quote(self, quote):
        symbol=quote.get("symbol")
        if symbol not in self.quote_labels:
            return
        bid=quote.get("bid"); ask=quote.get("ask")
        self.engine_status.setText("CONNECTED — live demo prices updating")
        labels=self.quote_labels[symbol]
        if bid is not None: labels[0].setText(f"{bid:.5f}" if symbol != "XAUUSD" else f"{bid:.2f}")
        if ask is not None: labels[1].setText(f"{ask:.5f}" if symbol != "XAUUSD" else f"{ask:.2f}")
        if bid is not None and ask is not None:
            spread=ask-bid
            labels[2].setText(f"{spread:.5f}" if symbol != "XAUUSD" else f"{spread:.2f}")
        event_ts=quote.get("timestamp")
        try:
            stamp=datetime.fromtimestamp(float(event_ts)/1000,timezone.utc).isoformat(timespec="milliseconds") if event_ts else datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        except (TypeError,ValueError,OSError):
            stamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        self.quote_time_labels[symbol].setText(stamp.replace("T"," ")[:19]+" • FEED")
        self.market_state.setText("LIVE • RECEIVING QUOTES")
        self.market_state.setObjectName("positive")
        self.feed_status.setText(f"Last market-data event: {stamp.replace('T',' ')[:19]} UTC. Quotes are read-only.")
        now=time.monotonic()
        if now-self.last_quote_persist.get(symbol,0)>=1.0:
            try: self.store.save_quote(symbol,bid,ask,stamp); self.last_quote_persist[symbol]=now
            except Exception as exc: self.log("ERROR","DATA",f"Could not persist quote: {exc}")
        if bid is not None and ask is not None:
            mid=(bid+ask)/2
            points=self.price_points.setdefault(symbol,[]); points.append(mid)
            if len(points)>600: del points[:-600]
            if symbol not in self.price_baseline: self.price_baseline[symbol]=mid
            if symbol not in self.session_baseline: self.session_baseline[symbol]=mid
            if symbol==self.chart_symbol and not self.chart_refresh_timer.isActive(): self.chart_refresh_timer.start()
        if now-self.last_quote_log.get(symbol,0)>=5.0:
            self.log("DEBUG", "QUOTE", f"{symbol} bid={bid} ask={ask}"); self.last_quote_log[symbol]=now

    def change_chart_symbol(self, symbol):
        self.chart_symbol=symbol
        self.refresh_price_chart()

    def refresh_price_chart(self):
        points=self.price_points.get(self.chart_symbol,[])
        self.price_series.clear()
        for i,price in enumerate(points): self.price_series.append(i,price)
        if points:
            low=min(points); high=max(points); pad=max((high-low)*0.12, abs(high)*0.00002)
            self.axis_x.setRange(0,max(10,len(points)-1))
            self.axis_y.setRange(low-pad,high+pad)
            self.price_chart.setTitle(f"{self.chart_symbol} • live demo mid-price")
            baseline=self.session_baseline.get(self.chart_symbol,points[0]); delta=points[-1]-baseline
            pip_size=0.01 if self.chart_symbol.endswith("JPY") else (0.01 if self.chart_symbol=="XAUUSD" else 0.0001)
            units=delta/pip_size
            label="points" if self.chart_symbol=="XAUUSD" else "pips"
            self.pips_label.setText(f"Session move: {units:+.1f} {label}")
        else:
            self.price_chart.setTitle(f"{self.chart_symbol} • waiting for live demo quotes")
            self.pips_label.setText("Session move: —")

    def open_data_folder(self):
        APP_DATA_DIR.mkdir(parents=True,exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(APP_DATA_DIR)))

    def backup_data(self):
        backup_dir=APP_DATA_DIR/"exports"; backup_dir.mkdir(parents=True,exist_ok=True)
        path=backup_dir/f"MT5AutoTrader_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
                if Path(self.store.path).exists(): z.write(self.store.path,'trading_journal.db')
                values={k:self.settings.value(k) for k in self.settings.allKeys()}
                z.writestr('settings.json',json.dumps(values,indent=2,default=str))
                for item in (APP_DATA_DIR/"imports").glob('*'):
                    if item.is_file(): z.write(item,f"imports/{item.name}")
                z.writestr('BACKUP_INFO.txt',f"MT5 Auto Trader {APP_VERSION} backup\nCreated: {datetime.now().isoformat()}\nContains local journal, quote history, imported CSVs and app settings. API credentials remain in Windows Credential Manager and are not included.")
            self.log("INFO","BACKUP",f"One-click backup created: {path}")
            QMessageBox.information(self,"Backup complete",f"Backup created successfully.\n\n{path}\n\nAPI secrets are not included. Copy this ZIP to cloud storage or an external drive for off-PC protection.")
        except Exception as exc:
            QMessageBox.critical(self,"Backup failed",str(exc))

    def check_updates(self):
        self.update_btn.setEnabled(False); self.update_btn.setText("Checking…")
        try:
            result=check_for_update(APP_VERSION)
            if not result.get("configured"):
                QMessageBox.information(self,"Updates not connected",result["message"]+"\n\nThe updater is implemented, but a GitHub Releases repository must be configured before the button can download signed-off releases.")
            elif not result.get("available"):
                QMessageBox.information(self,"No update available",result["message"]+f"\n\nInstalled: {APP_VERSION}\nLatest: {result['latest']}")
            else:
                answer=QMessageBox.question(self,"Install update",f"Version {result['latest']} is available.\n\nThe installer will be downloaded over HTTPS, checked against its SHA-256 digest, then launched. Your trading data is stored separately and will not be removed.\n\nInstall now?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
                if answer==QMessageBox.StandardButton.Yes:
                    installer=download_and_launch_update(result)
                    self.log("INFO","UPDATE",f"Verified installer downloaded: {installer}")
                    QApplication.instance().quit()
        except Exception as exc:
            QMessageBox.warning(self,"Update failed",f"The update could not be checked or installed. Your current installation has not been replaced.\n\n{exc}")
            self.log("ERROR","UPDATE",str(exc))
        finally:
            self.update_btn.setEnabled(True); self.update_btn.setText("Check for updates")

    def settings_tab(self):
        w=QWidget(); l=QVBoxLayout(w); p=self.panel(); f=QFormLayout(p)
        self.symbols=QComboBox(); self.symbols.addItems(["XAUUSD, EURUSD, GBPUSD, USDJPY","XAUUSD, EURUSD","XAUUSD only"])
        self.tf=QComboBox(); self.tf.addItems(["M5 — fast (recommended)","M1 — very fast / noisy","M15 — slower"])
        f.addRow("Markets",self.symbols); f.addRow("Signal timeframe",self.tf)
        l.addWidget(p)
        rp=self.panel(); r=QVBoxLayout(rp); r.setContentsMargins(18,16,18,16)
        r.addWidget(QLabel("Maximum risk per trade"))
        self.risk_slider=QSlider(Qt.Orientation.Horizontal); self.risk_slider.setRange(1,20); self.risk_slider.setValue(5); self.risk_slider.setTickInterval(1); self.risk_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.risk_value=QLabel("0.25% maximum risk per trade"); self.risk_value.setStyleSheet("font-size:16pt;font-weight:600")
        self.risk_slider.valueChanged.connect(self.update_risk_display); r.addWidget(self.risk_value); r.addWidget(self.risk_slider)
        r.addWidget(QLabel("Range: 0.05%–1.00%, in 0.05% steps. This is a ceiling, not a target. Adaptive logic only scales down."))
        l.addWidget(rp)
        limits=self.panel(); lf=QFormLayout(limits)
        self.daily_loss=QDoubleSpinBox(); self.daily_loss.setRange(.1,3); self.daily_loss.setSingleStep(.1); self.daily_loss.setValue(1.0); self.daily_loss.setSuffix(" %")
        self.max_positions=QSpinBox(); self.max_positions.setRange(1,3); self.max_positions.setValue(1)
        self.max_trades=QSpinBox(); self.max_trades.setRange(1,20); self.max_trades.setValue(8)
        lf.addRow("Daily equity loss stop",self.daily_loss); lf.addRow("Maximum simultaneous positions",self.max_positions); lf.addRow("Maximum trades per day",self.max_trades)
        l.addWidget(limits)
        # Restore previously saved controls from the per-user settings store.
        self.risk_slider.setValue(int(self.settings.value("risk_slider",5)))
        self.daily_loss.setValue(float(self.settings.value("daily_loss",1.0)))
        self.max_positions.setValue(int(self.settings.value("max_positions",1)))
        self.max_trades.setValue(int(self.settings.value("max_trades",8)))
        self.tf.setCurrentIndex(int(self.settings.value("timeframe_index",0)))
        self.symbols.setCurrentIndex(int(self.settings.value("watchlist_index",0)))
        b=QPushButton("Validate and save settings"); b.clicked.connect(self.validate_risk); l.addWidget(b); l.addStretch(); return w

    def backtest_tab(self):
        w=QWidget(); l=QVBoxLayout(w); p=self.panel(); f=QFormLayout(p)
        self.symbol=QComboBox(); self.symbol.setEditable(True); self.symbol.addItems(["XAUUSD","EURUSD","GBPUSD","USDJPY"])
        self.timeframe=QComboBox(); self.timeframe.addItems(["M5","M1","M15"])
        self.bt_risk=QDoubleSpinBox(); self.bt_risk.setRange(.05,1); self.bt_risk.setSingleStep(.05); self.bt_risk.setValue(.25); self.bt_risk.setSuffix(" %")
        f.addRow("Symbol label",self.symbol); f.addRow("Timeframe label",self.timeframe); f.addRow("Risk per trade",self.bt_risk)
        l.addWidget(p); b=QPushButton("Import historical OHLC CSV & run backtest"); b.clicked.connect(self.do_backtest); l.addWidget(b)
        self.bt_output=QPlainTextEdit(); self.bt_output.setReadOnly(True); self.bt_output.setPlaceholderText("CSV columns: time, open, high, low, close. Use one symbol and one timeframe per file."); l.addWidget(self.bt_output,1); return w

    def journal_tab(self):
        w=QWidget(); l=QVBoxLayout(w); self.journal=QPlainTextEdit(); self.journal.setReadOnly(True); l.addWidget(self.journal)
        b=QPushButton("Refresh"); b.clicked.connect(self.refresh_log); l.addWidget(b); return w

    def update_risk_display(self, value):
        ceiling=value*.05; self.risk_value.setText(f"{ceiling:.2f}% maximum risk per trade")
        eff,reason=adaptive_risk_pct(ceiling,confidence=.72,volatility_ratio=1.0,recent_trade_returns=[])
        self.risk_preview.setText(f"User ceiling: {ceiling:.2f}%  |  Example effective risk: {eff:.2f}%")

    def log(self,level,category,message):
        self.store.log(level,category,message)
        if hasattr(self,"events"): self.events.appendPlainText(f"{level} | {category} | {message}")

    def refresh_log(self):
        try:
            with self.store.connect() as db:
                rows=db.execute("SELECT created_at,level,category,message FROM events ORDER BY id DESC LIMIT 100").fetchall()
            self.journal.setPlainText("\n".join(" | ".join(map(str,row)) for row in rows))
        except Exception: pass

    def validate_risk(self):
        try:
            ceiling=self.risk_slider.value()*.05
            settings=RiskSettings(ceiling,self.daily_loss.value(),self.max_positions.value(),self.max_trades.value()); settings.validate()
            self.settings.setValue("risk_slider",self.risk_slider.value()); self.settings.setValue("daily_loss",self.daily_loss.value())
            self.settings.setValue("max_positions",self.max_positions.value()); self.settings.setValue("max_trades",self.max_trades.value())
            self.settings.setValue("timeframe_index",self.tf.currentIndex()); self.settings.setValue("watchlist_index",self.symbols.currentIndex())
            self.log("INFO","RISK",f"Validated and saved: ceiling={ceiling:.2f}%, daily stop={settings.max_daily_loss_pct:.2f}%, max positions={settings.max_open_positions}, max trades={settings.max_trades_per_day}.")
            QMessageBox.information(self,"Settings validated",f"Risk ceiling: {ceiling:.2f}% per trade\nDaily loss stop: {settings.max_daily_loss_pct:.2f}%\n\nAdaptive risk is permitted to reduce risk, never exceed your slider setting. Settings are not connected to broker execution yet.")
        except ValueError as e: QMessageBox.warning(self,"Invalid settings",str(e))

    def closeEvent(self, event):
        try:
            backup_dir=APP_DATA_DIR/"automatic_backups"; backup_dir.mkdir(parents=True,exist_ok=True)
            target=backup_dir/f"autosave_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
                if Path(self.store.path).exists(): z.write(self.store.path,'trading_journal.db')
                z.writestr('settings.json',json.dumps({k:self.settings.value(k) for k in self.settings.allKeys()},indent=2,default=str))
                for item in (APP_DATA_DIR/"imports").glob('*'):
                    if item.is_file(): z.write(item,f"imports/{item.name}")
            old=sorted(backup_dir.glob('autosave_*.zip'),key=lambda p:p.stat().st_mtime,reverse=True)
            for item in old[10:]: item.unlink(missing_ok=True)
        except Exception as exc:
            try: self.store.log("WARNING","BACKUP",f"Automatic close backup failed: {exc}")
            except Exception: pass
        event.accept()

    def do_backtest(self):
        path,_=QFileDialog.getOpenFileName(self,"Select historical OHLC CSV","","CSV files (*.csv)")
        if not path:return
        try:
            source=Path(path)
            import_dir=APP_DATA_DIR/"imports"; import_dir.mkdir(parents=True,exist_ok=True)
            stored=import_dir/f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{source.name}"
            shutil.copy2(source,stored)
            result=run_backtest(str(stored),risk_pct=self.bt_risk.value())
            self.store.save_backtest(self.symbol.currentText(),self.timeframe.currentText(),stored.name,result)
            pf="∞" if result['profit_factor']==float('inf') else f"{result['profit_factor']:.2f}"
            self.bt_output.setPlainText(f"SYMBOL: {self.symbol.currentText()} | TIMEFRAME: {self.timeframe.currentText()}\nTrades: {result['trades']}\nWin rate: {result['win_rate']:.1f}%\nNet P/L: {result['net_pnl']:.2f}\nFinal balance: {result['final_balance']:.2f}\nProfit factor: {pf}\nMax drawdown: {result['max_drawdown_pct']:.2f}%\n\n{result['warning']}\n\nResearch baseline only; transaction costs and live execution are not modelled.")
            self.log("INFO","BACKTEST",f"Backtest completed for {self.symbol.currentText()}: {result['trades']} closed trades.")
        except Exception as e:
            QMessageBox.critical(self,"Backtest failed",str(e)); self.log("ERROR","BACKTEST",str(e))


def main():
    app=QApplication(sys.argv); app.setApplicationName(APP_TITLE); win=MainWindow(); win.show(); sys.exit(app.exec())

if __name__ == "__main__": main()
