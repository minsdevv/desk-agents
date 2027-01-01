"""Desk Agents portable companion for Windows and macOS."""
from pathlib import Path
import json
from dataclasses import asdict
import sys
import time

from PySide6.QtCore import Qt, QSettings, QTimer, QThread, Signal, QUrl
from PySide6.QtGui import QPixmap, QImageReader, QCursor, QDesktopServices, QContextMenuEvent
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QVBoxLayout,
                               QHBoxLayout, QMenu, QFileDialog, QMessageBox, QGridLayout, QCheckBox,
                               QTabWidget, QSlider, QPlainTextEdit)

from desk_agents.providers import PROVIDERS
from desk_agents.centers import Notifications, QuotaCenter
from desk_agents.quota import read_quota, display
from desk_agents.timer import Pomodoro
from desk_agents import release, sprout, __version__
from desk_agents.quick import actions as wheel_actions, HOLD_MS, SIDE, DIAMETER
from desk_agents.sizing import SIZE_PRESETS, normalize_scale, size_label, focus_scale

DEFAULT = Path(__file__).resolve().parent / "assets/sprites/reimu/idle.png"


class Fetch(QThread):
    result = Signal(dict)
    partial = Signal(dict)

    def run(self):
        try:
            self.result.emit(read_quota(on_partial=self.partial.emit))
        except Exception:
            self.result.emit({})


class Companion(QLabel):
    checked_version = Signal(object)

    def __init__(self, settings=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAlignment(Qt.AlignCenter)
        self.setToolTip("Click for dashboard · Right-click for options · Hold right for Quick Actions")
        self.settings = settings if settings is not None else QSettings("DeskAgents", "Companion")
        try:
            self.scale = normalize_scale(self.settings.value("scale", 1.0))
        except (ValueError, TypeError, OverflowError):
            self.scale = 1.0
        try:
            self.timer = Pomodoro.restore(json.loads(self.settings.value("timer", "{}")))
        except (ValueError, TypeError):
            self.timer = Pomodoro()
        self.compact = QCheckBox("Shrink during focus sessions")
        self.compact.setChecked(self.settings.value("compact", False, type=bool))
        self.compact.toggled.connect(self.set_compact)
        self.origin = None
        self.joy_until = 0
        self.is_sprout = False
        self.frames = QTimer(self)
        self.frames.timeout.connect(self.update)
        self.right_hold = QTimer(self, singleShot=True)
        self.right_hold.timeout.connect(self.wheel)
        self.popup = None
        self.resize_picture(self.scale)
        self.notice = QLabel(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.notice.setAttribute(Qt.WA_ShowWithoutActivating)
        self.notice.setStyleSheet("background:#30482e;color:#fffced;padding:10px")
        self.dismiss = QTimer(self, singleShot=True)
        self.notifications = Notifications()
        self.dismiss.timeout.connect(self.next_notice)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setMaximumWidth(340)
        self.panel = QWidget(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.panel.setWindowTitle("Desk Agents")
        self.panel.setStyleSheet("""
            QWidget { background:#f7f4e8; color:#273626; font-size:14px; }
            QPushButton { background:#dfe9d0; border-radius:6px; padding:8px; }
            QPushButton:hover { background:#ccdcb7; }
            QPushButton:disabled { color:#758470; }
            QTabWidget::pane, QPlainTextEdit { border:0; }
            QTabBar::tab { padding:9px 14px; background:#f7f4e8; }
            QTabBar::tab:selected { background:#385c39; color:#fffced; border-radius:5px; }
            QPlainTextEdit { font-family:Consolas, Menlo, monospace; font-size:13px; }
            QSlider::groove:horizontal { height:5px; background:#ced8bd; }
            QSlider::handle:horizontal { background:#385c39; width:15px; margin:-5px 0; border-radius:7px; }
        """)
        outer = QVBoxLayout(self.panel)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        overview = QWidget()
        self.tabs.addTab(overview, "Overview")
        layout = QVBoxLayout(overview)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(QLabel("<b>✳  Quota remaining</b>"))
        self.refresh = QPushButton("Refresh")
        self.refresh.clicked.connect(self.check)
        header.addWidget(self.refresh)
        layout.addLayout(header)
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(9)
        for col, title in enumerate(("Provider", "5 hours", "Week")):
            grid.addWidget(QLabel(f"<b>{title}</b>"), 0, col)
        self.cells = {}
        for row, name in enumerate(PROVIDERS, 1):
            grid.addWidget(QLabel(name), row, 0)
            for col, key in enumerate(("5h", "week"), 1):
                cell = QLabel("—")
                cell.setMinimumWidth(136)
                self.cells[name, key] = cell
                grid.addWidget(cell, row, col)
        layout.addLayout(grid)
        self.budget = QLabel()
        layout.addWidget(self.budget)
        self.checked = QLabel("Checking…")
        layout.addWidget(self.checked)
        self.center = QuotaCenter()
        self.detail = self.text_page("Quota", "Remaining · time to reset", "Refresh", self.check)
        self.history = self.text_page("Alerts", "Recent alerts · this session", "Clear", self.clear_history)
        self.clock = QLabel()
        layout.addWidget(self.clock)
        self.timer_buttons = {}
        buttons = QHBoxLayout()
        for key, title in (("15", "15 / 5"), ("25", "25 / 5"), ("50", "50 / 10"),
                           ("pause", "Pause"), ("resume", "Resume"), ("stop", "Stop")):
            button = QPushButton(title)
            button.clicked.connect(lambda _, action=key: self.toggle_timer(action))
            self.timer_buttons[key] = button
            buttons.addWidget(button)
        layout.addLayout(buttons)
        settings_page = QWidget()
        self.tabs.addTab(settings_page, "Settings")
        layout = QVBoxLayout(settings_page)
        layout.setSpacing(12)
        self.debounce = QTimer(self, singleShot=True)
        self.debounce.timeout.connect(lambda: self.resize_picture(self.size_slider.value()/100))
        self.size_slider = self.slider(layout, "Size", 45, 300, round(self.scale*100))
        self.size_slider.valueChanged.connect(lambda _: self.debounce.start(130))
        opacity = self.slider(layout, "Opacity", 35, 100, self.settings.value("opacity", 100, type=int))
        opacity.valueChanged.connect(self.opacity_changed)
        self.setWindowOpacity(opacity.value()/100)
        self.warning = self.slider(layout, "Low quota · 0 disables", 0, 50, self.settings.value("warning", 10, type=int))
        self.warning.valueChanged.connect(lambda value: self.settings.setValue("warning", value))
        self.alerts = QCheckBox("Quota alerts")
        self.alerts.setChecked(self.settings.value("alerts", True, type=bool))
        self.alerts.toggled.connect(lambda value: self.settings.setValue("alerts", value))
        layout.addWidget(self.alerts)
        layout.addWidget(self.compact)
        self.auto_check = QCheckBox("Daily GitHub check")
        self.auto_check.setChecked(self.settings.value("update_checks", False, type=bool))
        self.auto_check.toggled.connect(self.auto_changed)
        self.new_release = None
        self.check_btn = QPushButton(f"Check · v{__version__}")
        self.check_btn.clicked.connect(self.check_version)
        self.checked_version.connect(self.release_result)
        updates = QHBoxLayout()
        updates.addWidget(self.auto_check)
        updates.addWidget(self.check_btn)
        layout.addLayout(updates)
        self.daily = QTimer(self)
        self.daily.timeout.connect(self.daily_check)
        self.daily.start(3600000)
        QTimer.singleShot(1500, self.daily_check)
        layout.addStretch()
        actions = QHBoxLayout()
        for label, fn in (("Sprout", self.use_sprout), ("Choose image", self.choose), ("Reset", self.reset), ("Quit", self.quit)):
            button = QPushButton(label)
            button.clicked.connect(fn)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.worker = Fetch(self)
        self.worker.result.connect(self.update_rows)
        self.worker.partial.connect(self.partial_rows)
        self.tabs.currentChanged.connect(self.render_pages)
        self.rows = {}
        self.checked_at = 0
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.advance)
        self.tick.start(1000)
        area = self.screen().availableGeometry()
        self.move(max(area.left(), area.right()-self.width()-30), max(area.top(), area.bottom()-self.height()-30))
        self.origin = None
        self.update_timer()
        if self.alerts.isChecked():
            self.check()

    def auto_changed(self, value):
        self.settings.setValue("update_checks", value)
        self.daily_check()

    def daily_check(self):
        if self.auto_check.isChecked() and not self.new_release and time.time() - self.settings.value("checked_release", 0, type=int) >= release.DAY:
            self.check_version()

    def check_version(self):
        if not self.check_btn.isEnabled():
            return
        if self.new_release:
            QDesktopServices.openUrl(QUrl(release.RELEASES))
            return
        self.check_btn.setEnabled(False)
        self.check_btn.setText("Checking…")
        release.check_async(self.checked_version.emit)

    def release_result(self, tag):
        self.check_btn.setEnabled(True)
        self.check_btn.setText(release.status(tag))
        if tag is not None:
            self.settings.setValue("checked_release", int(time.time()))
        if tag:
            self.notify("Update available", f"Desk Agents {tag} · open Settings")
        self.new_release = tag

    def text_page(self, title, caption, label, callback):
        page = QWidget()
        self.tabs.addTab(page, title)
        layout = QVBoxLayout(page)
        header = QHBoxLayout()
        header.addWidget(QLabel(caption))
        button = QPushButton(label)
        if title == "Quota":
            self.detail_reload = button
        button.clicked.connect(callback)
        header.addWidget(button)
        layout.addLayout(header)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        layout.addWidget(view)
        return view

    def render_pages(self):
        if self.tabs.currentIndex() == 2 and self.panel.isVisible():
            self.notifications.unread = 0
            text = self.notifications.text()
            if self.history.toPlainText() != text:
                self.history.setPlainText(text)
        unread = self.notifications.unread
        self.tabs.setTabText(2, f"Alerts · {unread}" if unread else "Alerts")
        if self.tabs.currentIndex() == 1:
            text = self.center.text(self.rows, time.time())
            if self.detail.toPlainText() != text:
                self.detail.setPlainText(text)

    def clear_history(self):
        self.notifications.clear()
        self.render_pages()

    def slider(self, layout, caption, low, high, current):
        label = QLabel()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setValue(current)
        slider.valueChanged.connect(lambda n: label.setText(f"{caption}    {n}%"))
        label.setText(f"{caption}    {slider.value()}%")
        layout.addWidget(label)
        layout.addWidget(slider)
        return slider

    def opacity_changed(self, value):
        self.settings.setValue("opacity", value)
        self.setWindowOpacity(value/100)

    def set_compact(self, value):
        self.settings.setValue("compact", value)
        self.resize_picture(self.scale)

    def resize_picture(self, scale):
        area = self.screen().availableGeometry()
        center, bottom = self.x()+self.width()//2, self.y()+self.height()
        effective = focus_scale(scale, self.compact.isChecked(), self.timer.phase, self.timer.paused)
        side = min(round(140 * effective), area.width(), area.height())
        self.setFixedSize(side, side)
        path = self.settings.value("picture", "sprout")
        if path == "sprout" or not self.picture(path):
            self.use_sprout()
        self.scale = scale
        if hasattr(self, "size_slider"):
            self.size_slider.setValue(round(scale*100))
            self.debounce.stop()
        self.settings.setValue("scale", scale)
        if self.isVisible():
            self.move(max(area.left(), min(center-side//2, area.right()+1-side)),
                      max(area.top(), min(bottom-side, area.bottom()+1-side)))
            for widget in (self.notice, self.panel):
                if widget.isVisible():
                    self.place(widget)

    def use_sprout(self):
        self.is_sprout = True
        self.settings.setValue("picture", "sprout")
        self.clear()
        self.frames.start(80)
        self.update()

    def paintEvent(self, event):
        if not self.is_sprout:
            return super().paintEvent(event)
        cursor = self.mapFromGlobal(QCursor.pos()) - self.rect().center()
        now = time.monotonic()
        sprout.draw(self, now, (cursor.x(), cursor.y()), self.origin is not None,
                    self.timer.phase == "focus" and not self.timer.paused, now < self.joy_until)

    def picture(self, path):
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if not size.isValid() or size.width()*size.height() > 24000000:
            return False
        reader.setScaledSize(size.scaled(self.size(), Qt.KeepAspectRatio))
        pix = QPixmap.fromImage(reader.read())
        if pix.isNull():
            return False
        self.frames.stop()
        self.is_sprout = False
        self.setPixmap(pix)
        if hasattr(self, "settings"):
            self.settings.setValue("picture", str(path))
        return True

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self.panel, "Choose image", "", "Image (*.png *.jpg *.jpeg)")
        if path and not self.picture(path):
            QMessageBox.warning(self.panel, "Desk Agents", "Choose a readable image under 24 megapixels.")

    def reset(self):
        self.picture(DEFAULT)

    def check(self):
        if not self.worker.isRunning():
            self.refresh.setEnabled(False)
            self.detail_reload.setEnabled(False)
            self.detail_reload.setText("Checking…")
            self.checked.setText("Checking…")
            self.worker.start()

    def partial_rows(self, rows):
        self.rows.update(rows)
        self.render()

    def update_rows(self, result):
        self.refresh.setEnabled(True)
        self.detail_reload.setEnabled(True)
        self.detail_reload.setText("Refresh")
        self.checked_at = time.time()
        self.rows = result.get("remaining", {})
        self.checked.setText(time.strftime("Checked %H:%M · local reset times") if any(self.rows.values())
                             else "No quota reports available")
        self.render()
        for title, detail in self.center.observe(self.rows, self.warning.value(), time.time()):
            if self.alerts.isChecked():
                self.notify(title, detail)

    def render(self):
        self.render_pages()
        for (name, key), cell in self.cells.items():
            value = self.rows.get(name, {}).get(key)
            text = display(value, time.time())
            low = bool(text != "—" and self.warning.value() and value[0] <= self.warning.value())
            if text != cell.text() or low != bool(cell.styleSheet()):
                cell.setText(text)
                cell.setStyleSheet("color:#a23e21;font-weight:bold" if low else "")
        budget = self.rows.get("OpenRouter")
        self.budget.setVisible(budget is not None)
        self.budget.setText("OpenRouter budget   " + display((budget or {}).get("budget"), time.time()))

    def advance(self):
        message = self.timer.advance(int(time.time()))
        if message:
            self.save_timer()
            self.notify("Pomodoro", message)
        if self.panel.isVisible():
            self.render()
            self.update_timer()
        age = time.time() - self.checked_at
        if (self.panel.isVisible() and age >= 120) or (self.alerts.isChecked() and age >= 300):
            self.check()

    def update_timer(self):
        timer = self.timer
        self.clock.setText(f"{timer.label()}   ·   {timer.completed} completed")
        show = ("15", "25", "50") if timer.phase == "idle" else ("resume" if timer.paused else "pause", "stop")
        for key, button in self.timer_buttons.items():
            button.setVisible(key in show)

    def save_timer(self):
        self.settings.setValue("timer", json.dumps(asdict(self.timer)))
        if self.compact.isChecked():
            self.resize_picture(self.scale)

    def toggle_timer(self, action="25"):
        if self.timer.change(action, int(time.time())):
            self.save_timer()
            self.update_timer()

    def notify(self, title, detail):
        self.joy_until = time.monotonic() + 1.3
        self.notifications.add(title, detail)
        self.render_pages()
        if not self.dismiss.isActive():
            self.next_notice()

    def next_notice(self):
        if not self.notifications.pending:
            self.notice.hide()
            return
        entry = self.notifications.pending.popleft()
        self.notice.setText(entry.title + "\n" + entry.detail)
        self.notice.adjustSize()
        self.place(self.notice)
        self.notice.show()
        self.dismiss.start(7000)

    def place(self, widget):
        area = self.screen().availableGeometry()
        x = max(area.left(), min(self.x(), area.right()-widget.width()))
        y = self.y()-widget.height()-6
        widget.move(x, y if y >= area.top() else min(area.bottom()-widget.height(), self.y()+self.height()+6))

    def dashboard(self, page=0):
        self.tabs.setCurrentIndex(int(page))
        self.panel.adjustSize()
        self.place(self.panel)
        self.panel.show()
        self.advance()
        self.panel.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton and self.origin is None:
            self.right_hold.start(HOLD_MS)
        if event.button() == Qt.LeftButton:
            self.origin = event.globalPosition().toPoint()
            self.offset = self.origin - self.pos()
            self.moved = False

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            pos = event.globalPosition().toPoint()
            if self.moved or (pos-self.origin).manhattanLength() > 6:
                self.moved = True
                self.move(pos-self.offset)
                if self.notice.isVisible():
                    self.place(self.notice)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton and self.right_hold.isActive():
            self.right_hold.stop()
            self.show_menu(event.globalPosition().toPoint())
            return
        if self.origin is not None and event.button() == Qt.LeftButton:
            self.origin = None
            self.joy_until = time.monotonic() + 1
            if not self.moved:
                self.dashboard()

    def wheel(self):
        if self.popup:
            self.popup.close()
        popup = self.popup = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        popup.setAttribute(Qt.WA_TranslucentBackground)
        popup.setFixedSize(SIDE, SIDE)
        ring = QWidget(popup)
        ring.setFixedSize(SIDE, SIDE)
        ring.setStyleSheet("""
            QWidget { background:rgba(37,60,39,186); border-radius:136px; }
            QPushButton { background:#f7f4e8; border:2px solid #8baa78; border-radius:37px;
                          color:#263e27; font:bold 12px monospace; }
            QPushButton:hover { background:#d5edb7; }
        """)
        for label, action, x, y in wheel_actions(self.timer):
            button = QPushButton(label, ring)
            button.setGeometry(x, y, DIAMETER, DIAMETER)
            button.clicked.connect(lambda _, key=action: self.select_action(key))
        area = self.screen().availableGeometry()
        center = self.geometry().center()
        popup.move(max(area.left(), min(center.x()-SIDE//2, area.right()-SIDE)),
                   max(area.top(), min(center.y()-SIDE//2, area.bottom()-SIDE)))
        popup.show()
        QTimer.singleShot(9000, popup.close)

    def select_action(self, key):
        self.popup.close()
        if key in ("25", "pause", "resume"):
            self.toggle_timer(key)
        elif key != "close":
            self.dashboard(["home", "quota", "alerts", "settings"].index(key))

    def contextMenuEvent(self, event):
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            self.show_menu(event.globalPos())
        event.accept()

    def show_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Dashboard").triggered.connect(self.dashboard)
        sizes = menu.addMenu(f"Size · {self.scale:.0%}")
        for name, scale in SIZE_PRESETS.items():
            action = sizes.addAction(size_label(name))
            action.setCheckable(True)
            action.setChecked(self.scale == scale)
            action.triggered.connect(lambda checked, value=scale: self.resize_picture(value))
        for label, fn in (("Choose image…", self.choose),
                          ("Reset image", self.reset), ("Quit", self.quit)):
            menu.addAction(label).triggered.connect(fn)
        menu.exec(pos)
        menu.deleteLater()

    def quit(self):
        self.tick.stop()
        self.frames.stop()
        if self.popup:
            self.popup.close()
        self.hide()
        self.panel.hide()
        self.notice.hide()
        if self.debounce.isActive():
            self.resize_picture(self.size_slider.value()/100)
        if self.worker.isRunning():
            self.worker.finished.connect(QApplication.quit)
        if not self.worker.isRunning():
            QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    smoke = "--smoke-test" in sys.argv
    if smoke:
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(tmp.name) / "smoke.ini"), QSettings.IniFormat)
        read_quota = lambda **kwargs: {"remaining": {"Codex": {"5h": (25, None)}}}
    pet = Companion(settings if smoke else None)
    pet.show()
    if smoke:
        pet.resize_picture(3.0)
        assert pet.width() == min(420, pet.screen().availableGeometry().width(), pet.screen().availableGeometry().height())
        assert float(pet.settings.value("scale")) == 3.0
        pet.resize_picture(1.0)
        pet.dashboard()
        assert pet.is_sprout and not pet.grab().isNull()
        pet.reset()
        assert pet.pixmap() and not pet.pixmap().isNull()
        pet.use_sprout()
        pet.wheel()
        assert pet.popup.isVisible()
        pet.select_action("settings")
        assert pet.tabs.currentIndex() == 3
        pet.worker.wait()
        app.processEvents()
        assert pet.cells["Codex", "5h"].text() == "25%"
        pet.compact.setChecked(True)
        pet.toggle_timer()
        assert pet.timer.phase == "focus" and pet.width() < 140
        pet.toggle_timer("pause")
        assert pet.timer.paused and pet.width() == 140
        pet.toggle_timer("resume")
        pet.toggle_timer("stop")
        assert pet.timer.phase == "idle"
        pet.tabs.setCurrentIndex(1)
        assert "Codex" in pet.detail.toPlainText()
        pet.notify("Test", "Saved")
        pet.tabs.setCurrentIndex(2)
        assert "Saved" in pet.history.toPlainText()
        pet.clear_history()
        assert not pet.notifications.history
        pet.tabs.setCurrentIndex(3)
        pet.size_slider.setValue(175)
        QTimer.singleShot(250, pet.quit)
    sys.exit(app.exec())
