"""Desk Agents portable companion for Windows and macOS."""
from pathlib import Path
import sys
import time

from PySide6.QtCore import Qt, QSettings, QTimer, QThread, Signal
from PySide6.QtGui import QPixmap, QImageReader
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QVBoxLayout,
                               QHBoxLayout, QMenu, QFileDialog, QMessageBox, QGridLayout, QCheckBox)

from desk_agents.providers import Refills, PROVIDERS
from desk_agents.quota import read_quota, display
from desk_agents.timer import Pomodoro
from desk_agents.sizing import SIZE_PRESETS, normalize_scale, size_label

DEFAULT = Path(__file__).resolve().parent / "assets/sprites/reimu/idle.png"


class Fetch(QThread):
    result = Signal(dict)

    def run(self):
        try:
            self.result.emit(read_quota())
        except Exception:
            self.result.emit({})


class Companion(QLabel):
    def __init__(self, settings=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAlignment(Qt.AlignCenter)
        self.setToolTip("Click for dashboard · Drag to move · Right-click for options")
        self.settings = settings if settings is not None else QSettings("DeskAgents", "Companion")
        try:
            self.scale = normalize_scale(self.settings.value("scale", 1.0))
        except (ValueError, TypeError, OverflowError):
            self.scale = 1.0
        self.resize_picture(self.scale)
        self.notice = QLabel(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.notice.setAttribute(Qt.WA_ShowWithoutActivating)
        self.notice.setStyleSheet("background:#30482e;color:#fffced;padding:10px")
        self.dismiss = QTimer(self, singleShot=True)
        self.dismiss.timeout.connect(self.notice.hide)
        self.panel = QWidget(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.panel.setWindowTitle("Desk Agents")
        self.panel.setStyleSheet("""
            QWidget { background:#f7f4e8; color:#273626; font-size:14px; }
            QPushButton { background:#dfe9d0; border-radius:6px; padding:8px; }
            QPushButton:hover { background:#ccdcb7; }
            QPushButton:disabled { color:#758470; }
        """)
        layout = QVBoxLayout(self.panel)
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
        self.alerts = QCheckBox("Notify when quota returns to 100%")
        self.alerts.setChecked(self.settings.value("alerts", True, type=bool))
        self.alerts.toggled.connect(lambda value: self.settings.setValue("alerts", value))
        layout.addWidget(self.alerts)
        self.timer = Pomodoro()
        self.focus = QPushButton("Focus 25 min")
        self.focus.clicked.connect(self.toggle_timer)
        layout.addWidget(self.focus)
        actions = QHBoxLayout()
        for label, fn in (("Choose image", self.choose), ("Reset image", self.reset), ("Quit", self.quit)):
            button = QPushButton(label)
            button.clicked.connect(fn)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.worker = Fetch(self)
        self.worker.result.connect(self.update_rows)
        self.refills = Refills()
        self.rows = {}
        self.checked_at = 0
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.advance)
        self.tick.start(1000)
        area = self.screen().availableGeometry()
        self.move(max(area.left(), area.right()-self.width()-30), max(area.top(), area.bottom()-self.height()-30))
        self.origin = None
        self.check()

    def resize_picture(self, scale):
        area = self.screen().availableGeometry()
        center, bottom = self.x()+self.width()//2, self.y()+self.height()
        side = min(round(140 * scale), area.width(), area.height())
        self.setFixedSize(side, side)
        if not self.picture(self.settings.value("picture", str(DEFAULT))):
            self.picture(DEFAULT)
        self.scale = scale
        self.settings.setValue("scale", scale)
        if self.isVisible():
            self.move(max(area.left(), min(center-side//2, area.right()+1-side)),
                      max(area.top(), min(bottom-side, area.bottom()+1-side)))
            for widget in (self.notice, self.panel):
                if widget.isVisible():
                    self.place(widget)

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
            self.checked.setText("Checking…")
            self.worker.start()

    def update_rows(self, result):
        self.refresh.setEnabled(True)
        self.checked_at = time.time()
        self.rows = result.get("remaining", {})
        self.checked.setText(time.strftime("Checked %H:%M · local reset times") if any(self.rows.values())
                             else "No quota reports available")
        self.render()
        events = self.refills.update(self.rows)
        if events and self.alerts.isChecked():
            self.notify("Quota full\n" + "\n".join(events))

    def render(self):
        for (name, key), cell in self.cells.items():
            cell.setText(display(self.rows.get(name, {}).get(key), time.time()))
        budget = self.rows.get("OpenRouter")
        self.budget.setVisible(budget is not None)
        self.budget.setText("OpenRouter budget   " + display((budget or {}).get("budget"), time.time()))

    def advance(self):
        message = self.timer.advance(int(time.time()))
        if message:
            self.notify(message)
        if self.panel.isVisible():
            self.render()
            self.focus.setText("Focus 25 min" if self.timer.phase == "idle" else
                               self.timer.label() + (" · Resume" if self.timer.paused else " · Pause"))
        age = time.time() - self.checked_at
        if (self.panel.isVisible() and age >= 120) or (self.alerts.isChecked() and age >= 300):
            self.check()

    def toggle_timer(self):
        action = "25" if self.timer.phase == "idle" else ("resume" if self.timer.paused else "pause")
        self.timer.change(action, int(time.time()))
        self.advance()

    def notify(self, message):
        self.notice.setText(message)
        self.notice.adjustSize()
        self.place(self.notice)
        self.notice.show()
        self.dismiss.start(7000)

    def place(self, widget):
        area = self.screen().availableGeometry()
        x = max(area.left(), min(self.x(), area.right()-widget.width()))
        y = self.y()-widget.height()-6
        widget.move(x, y if y >= area.top() else min(area.bottom()-widget.height(), self.y()+self.height()+6))

    def dashboard(self):
        self.panel.adjustSize()
        self.place(self.panel)
        self.panel.show()
        self.advance()
        self.panel.raise_()

    def mousePressEvent(self, event):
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
        if self.origin is not None and event.button() == Qt.LeftButton:
            self.origin = None
            if not self.moved:
                self.dashboard()

    def contextMenuEvent(self, event):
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
        menu.exec(event.globalPos())

    def quit(self):
        self.tick.stop()
        self.hide()
        self.panel.hide()
        self.notice.hide()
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
        read_quota = lambda: {"remaining": {"Codex": {"5h": (25, None)}}}
    pet = Companion(settings if smoke else None)
    pet.show()
    if smoke:
        pet.resize_picture(3.0)
        assert pet.width() == min(420, pet.screen().availableGeometry().width(), pet.screen().availableGeometry().height())
        assert float(pet.settings.value("scale")) == 3.0
        pet.resize_picture(1.0)
        pet.dashboard()
        assert pet.pixmap() and not pet.pixmap().isNull()
        pet.worker.wait()
        app.processEvents()
        assert pet.cells["Codex", "5h"].text() == "25%"
        pet.toggle_timer()
        assert pet.timer.phase == "focus"
        QTimer.singleShot(50, pet.quit)
    sys.exit(app.exec())
