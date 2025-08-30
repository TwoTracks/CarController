import os
import sys
import subprocess
import shutil
import time
from datetime import datetime

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QAction
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QLabel,
    QHBoxLayout,
    QVBoxLayout,
    QPushButton,
    QFileDialog,
    QSystemTrayIcon,
    QMenu,
)

import psutil
import threading


APP_DIR = os.path.dirname(os.path.abspath(__file__))
VIDEOS_DIR = os.path.join(APP_DIR, "videos")
ICONS_DIR = os.path.join(APP_DIR, "icons")
SOUNDS_DIR = os.path.join(APP_DIR, "sounds")
SHORTCUTS_DIR = os.path.join(APP_DIR, "shortcuts")
MPV_EXE = os.path.join(APP_DIR, "mpv", "mpv.exe")  # used on Windows


def load_icon(name: str) -> QIcon:
    path = os.path.join(ICONS_DIR, name)
    if not os.path.isfile(path):
        pix = QtGui.QPixmap(64, 64)
        pix.fill(Qt.transparent)
        return QIcon(pix)
    return QIcon(path)


def play_sound(name: str) -> None:
    try:
        import pygame

        pygame.mixer.init()
        sound_path = os.path.join(SOUNDS_DIR, name)
        if os.path.isfile(sound_path):
            sound = pygame.mixer.Sound(sound_path)
            sound.play()
    except Exception:
        pass


class CircularButton(QPushButton):
    def __init__(self, icon_name: str, label: str, parent=None):
        super().__init__(parent)
        self.default_label = label
        self.current_label = label
        self.setIcon(load_icon(icon_name))
        self.setIconSize(QtCore.QSize(48, 48))
        self.setFixedSize(84, 84)
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)
        self.highlighted = False
        self.grayed = False

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        rect = self.rect()
        bg_color = QtGui.QColor(255, 255, 255, 20)
        if self.highlighted:
            bg_color = QtGui.QColor(90, 160, 255, 160)
        if self.grayed:
            bg_color = QtGui.QColor(120, 120, 120, 80)
        painter.setBrush(bg_color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(rect.adjusted(2, 2, -2, -2))
        super().paintEvent(event)

    def set_highlight(self, value: bool) -> None:
        self.highlighted = value
        self.update()

    def set_grayed(self, value: bool) -> None:
        self.grayed = value
        self.setEnabled(not value)
        self.update()


class BackgroundWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.media_label = QLabel(self)
        self.media_label.setScaledContents(True)
        self.media_label.setAlignment(Qt.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.media_label)

        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._animate_placeholder)
        self._phase = 0
        self.set_background()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_background_pixmap()

    def set_background(self) -> None:
        bg = None
        for ext in (".mp4", ".webm", ".gif", ".png", ".jpg", ".jpeg"):
            candidate = os.path.join(VIDEOS_DIR, f"background{ext}")
            if os.path.isfile(candidate):
                bg = candidate
                break
        if bg and bg.lower().endswith(".gif"):
            movie = QtGui.QMovie(bg)
            movie.setCacheMode(QtGui.QMovie.CacheAll)
            movie.start()
            self.media_label.setMovie(movie)
            self.timer.stop()
        elif bg and bg.lower().endswith((".png", ".jpg", ".jpeg")):
            pix = QtGui.QPixmap(bg)
            self.media_label.setPixmap(pix)
            self.timer.stop()
        else:
            # For video formats, we show a dark placeholder. Video playback for
            # background is intentionally skipped; spec focuses on "background"
            # loaded and video support primarily for hibernation.
            self.media_label.setStyleSheet("background-color: #101014;")
            self.timer.start()
        self._update_background_pixmap()

    def _update_background_pixmap(self) -> None:
        if self.media_label.movie():
            return
        pix = self.media_label.pixmap()
        if pix is None:
            return
        scaled = pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self.media_label.setPixmap(scaled)

    def _animate_placeholder(self) -> None:
        # Subtle gradient pulse to avoid static black screen
        self._phase = (self._phase + 1) % 360
        base = 16
        delta = int(8 + 6 * (1 + QtCore.qSin(QtCore.qDegreesToRadians(self._phase))))
        c = base + delta
        self.media_label.setStyleSheet(f"background-color: rgb({c},{c},{c});")


class TopInfoWidget(QWidget):
    select_hibernate_requested = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.game_name_label = QLabel("Lil Gator Game")
        self.game_exe_label = QLabel("lil gator game")
        self.game_name_label.setStyleSheet("color: white; font-size: 16px;")
        self.game_exe_label.setStyleSheet("color: #cfcfd6; font-size: 12px;")

        self.pick_btn = QPushButton("Select hibernation video")
        self.pick_btn.setStyleSheet(
            "QPushButton { color: white; background: rgba(255,255,255,0.08); padding: 6px 10px; border-radius: 6px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.15); }"
        )
        self.pick_btn.clicked.connect(self.select_hibernate_requested.emit)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(4)
        layout.addWidget(self.game_name_label)
        layout.addWidget(self.game_exe_label)
        layout.addWidget(self.pick_btn)

    def set_game_info(self, name: str, exe: str) -> None:
        self.game_name_label.setText(name)
        self.game_exe_label.setText(exe)


class BatteryClockWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.label = QLabel()
        self.label.setStyleSheet("color: white; font-size: 14px;")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addStretch(1)
        layout.addWidget(self.label)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._update)
        self.timer.start()
        self._update()

    def _update(self) -> None:
        battery_text = ""
        try:
            battery = psutil.sensors_battery()
            if battery is not None:
                percent = int(battery.percent)
                charging = battery.power_plugged
                battery_text = f"{percent}% "
                # Render basic battery icon via unicode and charging overlay indicator
                icon = "[" + ("#" * max(1, percent // 20)).ljust(5, "-") + "]"
                if charging:
                    icon = "⚡" + icon
                battery_text += icon + "  "
        except Exception:
            pass
        now = datetime.now().strftime("%I:%M %p").lstrip("0")
        self.label.setText(f"{battery_text}{now}")


class LauncherWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("LauncherWindow")
        self.setWindowTitle("Launcher")
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.BlankCursor)
        self.setStyleSheet("background-color: black;")

        self.background = BackgroundWidget(self)
        self.top_left = TopInfoWidget(self)
        self.top_right = BatteryClockWidget(self)

        # Bottom icons
        self.actions = [
            ("playnite.png", "Open Playnite", self.action_open_playnite),
            ("moon.png", "Hibernate", self.action_hibernate),
            ("resume.png", "Resume", self.action_resume_game),
            ("close.png", "Close", self.action_close_game),
            ("power.png", "Shut Down", self.action_shutdown),
        ]
        self.buttons: list[CircularButton] = []
        self.labels: list[QLabel] = []
        self.selected_index = 0

        bottom_bar = QWidget(self)
        bottom_bar.setAttribute(Qt.WA_TranslucentBackground)
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(40, 8, 40, 24)
        bottom_layout.setSpacing(36)
        bottom_layout.addStretch(1)
        for icon, text, _ in self.actions:
            container = QVBoxLayout()
            container.setSpacing(8)
            btn = CircularButton(icon, text)
            lbl = QLabel(" ")
            lbl.setAlignment(Qt.AlignHCenter)
            lbl.setStyleSheet("color: white; font-size: 14px;")
            btn.clicked.connect(self._make_trigger(len(self.buttons)))
            self.buttons.append(btn)
            self.labels.append(lbl)
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(6)
            v.addWidget(btn, 0, Qt.AlignHCenter)
            v.addWidget(lbl, 0, Qt.AlignHCenter)
            bottom_layout.addWidget(w)
        bottom_layout.addStretch(1)

        # Root layout
        root = QtWidgets.QGridLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.background, 0, 0)
        root.addWidget(bottom_bar, 1, 0, Qt.AlignBottom)

        # Overlay positions for top widgets
        self.top_left.setParent(self)
        self.top_right.setParent(self)
        self.top_left.select_hibernate_requested.connect(self._select_hibernation_video)

        self.setFocusPolicy(Qt.StrongFocus)
        self._update_selection(0)

        self.game_running_name = None
        self.game_running_exe = None
        self._update_game_info_dynamic()

        self.hide_cursor_timer = QTimer(self)
        self.hide_cursor_timer.setInterval(2000)
        self.hide_cursor_timer.setSingleShot(True)
        self.hide_cursor_timer.timeout.connect(lambda: self.setCursor(Qt.BlankCursor))

        # Gamepad input polling (best-effort)
        try:
            import pygame

            pygame.init()
            pygame.joystick.init()
            self._gp_last_axis_time = 0.0
            self._gp_axis_repeat_delay = 0.2
            self._gp_deadzone = 0.5
            self.gamepad_timer = QTimer(self)
            self.gamepad_timer.setInterval(30)
            self.gamepad_timer.timeout.connect(self._poll_gamepad)
            self.gamepad_timer.start()
        except Exception:
            pass

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._reposition_overlays()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reposition_overlays()

    def _reposition_overlays(self) -> None:
        self.top_left.move(12, 12)
        w = self.top_right.sizeHint().width()
        self.top_right.move(self.width() - w - 12, 12)

    # Navigation
    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_D):
            self.navigate(1)
        elif key in (Qt.Key_Left, Qt.Key_A):
            self.navigate(-1)
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.trigger_selected()
        elif key == Qt.Key_Escape:
            self.minimize_to_tray()
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        self.setCursor(Qt.ArrowCursor)
        self.hide_cursor_timer.start()
        super().mouseMoveEvent(event)

    def navigate(self, delta: int) -> None:
        play_sound("navigate.wav")
        new_index = (self.selected_index + delta) % len(self.buttons)
        self._update_selection(new_index)

    def _update_selection(self, index: int) -> None:
        for i, btn in enumerate(self.buttons):
            btn.set_highlight(i == index)
            self.labels[i].setText(btn.current_label if i == index else " ")
        self.selected_index = index

    def _make_trigger(self, index: int):
        def _t():
            self._update_selection(index)
            self.trigger_selected()
        return _t

    def trigger_selected(self) -> None:
        play_sound("select.wav")
        _, _, handler = self.actions[self.selected_index]
        handler()

    # Actions
    def action_open_playnite(self) -> None:
        shortcut = os.path.join(SHORTCUTS_DIR, "playnite")
        try:
            if sys.platform.startswith("win"):
                os.startfile(shortcut)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([shortcut], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        self.minimize_to_tray()

    def _select_hibernation_video(self) -> None:
        play_sound("select.wav")
        dlg = QFileDialog(self, "Select Hibernation Video")
        dlg.setNameFilters(["Video files (*.mp4 *.webm)"])
        dlg.setFileMode(QFileDialog.ExistingFile)
        if dlg.exec() == QFileDialog.Accepted:
            path = dlg.selectedFiles()[0]
            # Remove existing
            for name in os.listdir(VIDEOS_DIR):
                if name.lower().startswith("hibernate video"):
                    try:
                        os.remove(os.path.join(VIDEOS_DIR, name))
                    except Exception:
                        pass
            # Copy and rename preserving extension
            ext = os.path.splitext(path)[1]
            dest = os.path.join(VIDEOS_DIR, f"hibernate video{ext}")
            try:
                shutil.copy2(path, dest)
            except Exception:
                pass

    def action_hibernate(self) -> None:
        # Disconnect controller (Windows DS4Windows). Best-effort only.
        try:
            if sys.platform.startswith("win"):
                subprocess.Popen(["DS4Windows.exe", "-command", "Disconnect"], shell=True)
        except Exception:
            pass

        # Black screen overlay
        overlay = QLabel(self)
        overlay.setStyleSheet("background-color: black;")
        overlay.setGeometry(self.rect())
        overlay.show()
        QApplication.processEvents()

        # Play hibernation video via mpv (Windows)
        hib_file = None
        for ext in (".mp4", ".webm"):
            cand = os.path.join(VIDEOS_DIR, f"hibernate video{ext}")
            if os.path.isfile(cand):
                hib_file = cand
                break
        if hib_file and os.path.isfile(MPV_EXE) and sys.platform.startswith("win"):
            try:
                subprocess.Popen([
                    MPV_EXE,
                    "--no-keepaspect",
                    "--fs",
                    "--no-osc",
                    "--ontop",
                    "--no-input-cursor",
                    hib_file,
                ])
            except Exception:
                pass

        # Hibernate OS
        try:
            if sys.platform.startswith("win"):
                subprocess.run(["shutdown", "/h"], check=False)
            elif sys.platform.startswith("linux"):
                subprocess.run(["systemctl", "hibernate"])  # needs permissions
            elif sys.platform == "darwin":
                subprocess.run(["pmset", "sleepnow"])  # closest equivalent
        except Exception:
            pass

    def action_resume_game(self) -> None:
        self._transient_message("Resuming" + (f" {self.game_running_name}" if self.game_running_name else ""))
        # Bring game to foreground - placeholder best-effort
        self.minimize_to_tray()

    def action_close_game(self) -> None:
        self._transient_message("Closing" + (f" {self.game_running_name}" if self.game_running_name else ""))
        # Attempt to terminate process if detected
        if self.game_running_exe:
            for proc in psutil.process_iter(["name"]):
                try:
                    if proc.info.get("name", "").lower() == self.game_running_exe.lower():
                        proc.terminate()
                except Exception:
                    continue
        self.minimize_to_tray()

    def action_shutdown(self) -> None:
        reply = QtWidgets.QMessageBox.question(
            self,
            "ARE YOU SURE YOU WANT TO SHUTDOWN",
            "all programs will be closed and any unsaved work will be lost",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if reply == QtWidgets.QMessageBox.Yes:
            try:
                if sys.platform.startswith("win"):
                    subprocess.Popen(["shutdown", "/s", "/t", "0"]) 
                elif sys.platform.startswith("linux"):
                    subprocess.Popen(["systemctl", "poweroff"]) 
                elif sys.platform == "darwin":
                    subprocess.Popen(["osascript", "-e", 'tell app "System Events" to shut down'])
            except Exception:
                pass

    def _transient_message(self, text: str, duration_ms: int = 1200) -> None:
        lbl = QLabel(text, self)
        lbl.setStyleSheet("color: white; background: rgba(0,0,0,180); padding: 16px 24px; border-radius: 10px; font-size: 18px;")
        lbl.adjustSize()
        lbl.move(self.rect().center() - lbl.rect().center())
        lbl.show()
        QtCore.QTimer.singleShot(duration_ms, lbl.deleteLater)

    # Game detection
    def _update_game_info_dynamic(self) -> None:
        # Placeholder: detect the most CPU hungry process not on exclusions
        exclusions = {name.lower() for name in DEFAULT_EXCLUSIONS}
        running = []
        for proc in psutil.process_iter(["name", "cpu_percent"]):
            try:
                name = proc.info.get("name") or ""
                if not name:
                    continue
                if name.lower() in exclusions:
                    continue
                running.append((name, proc.info.get("cpu_percent") or 0))
            except Exception:
                continue
        running.sort(key=lambda x: x[1], reverse=True)
        if running:
            self.game_running_name = os.path.splitext(running[0][0])[0]
            self.game_running_exe = running[0][0]
            self.top_left.set_game_info(self.game_running_name, self.game_running_exe)
            # Update labels and enable buttons
            self.buttons[2].set_grayed(False)
            self.buttons[3].set_grayed(False)
            self.buttons[2].current_label = f"Resume {self.game_running_name}"
            self.buttons[3].current_label = f"Close {self.game_running_name}"
        else:
            self.game_running_name = None
            self.game_running_exe = None
            self.top_left.set_game_info("", "")
            self.buttons[2].set_grayed(True)
            self.buttons[3].set_grayed(True)
            self.buttons[2].current_label = "Resume"
            self.buttons[3].current_label = "Close"
        # Refresh label below the selected item
        self._update_selection(self.selected_index)
        QtCore.QTimer.singleShot(3000, self._update_game_info_dynamic)

    def minimize_to_tray(self) -> None:
        play_sound("back.wav")
        self.hide()
        QApplication.setQuitOnLastWindowClosed(False)

    # Gamepad polling
    def _poll_gamepad(self) -> None:
        try:
            import pygame

            pygame.event.pump()
            # Use first joystick if available
            if pygame.joystick.get_count() == 0:
                return
            js = pygame.joystick.Joystick(0)
            js.init()

            # D-Pad (hat)
            for h in range(js.get_numhats()):
                hat = js.get_hat(h)
                if hat[0] > 0:
                    self._maybe_axis_nav(+1)
                elif hat[0] < 0:
                    self._maybe_axis_nav(-1)

            # Left analog X (axis 0)
            if js.get_numaxes() > 0:
                x = js.get_axis(0)
                if x > self._gp_deadzone:
                    self._maybe_axis_nav(+1)
                elif x < -self._gp_deadzone:
                    self._maybe_axis_nav(-1)

            # Buttons: A/X -> select; B/O -> back
            if js.get_numbuttons() >= 2:
                a_pressed = js.get_button(0)
                b_pressed = js.get_button(1)
                # Edge detection via small cooldown window
                now = time.time()
                if a_pressed and now - getattr(self, "_gp_last_a", 0) > 0.25:
                    self._gp_last_a = now
                    self.trigger_selected()
                if b_pressed and now - getattr(self, "_gp_last_b", 0) > 0.25:
                    self._gp_last_b = now
                    self.minimize_to_tray()
        except Exception:
            pass

    def _maybe_axis_nav(self, direction: int) -> None:
        now = time.time()
        if now - self._gp_last_axis_time > self._gp_axis_repeat_delay:
            self._gp_last_axis_time = now
            self.navigate(direction)


DEFAULT_EXCLUSIONS = [
    # Easy-to-edit: add program exe names to ignore from detection
    "explorer.exe",
    "steam.exe",
    "discord.exe",
    "epicgameslauncher.exe",
    "steamservice.exe",
]


class TrayApp(QtCore.QObject):
    hotkey_trigger = QtCore.Signal()
    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.window = LauncherWindow()

        self.tray = QSystemTrayIcon(load_icon("playnite.png"))
        self.tray.setToolTip("Launcher")
        menu = QMenu()
        act_open = QAction("Open", menu)
        act_exit = QAction("Exit", menu)
        act_open.triggered.connect(self.show_window)
        act_exit.triggered.connect(self.exit_app)
        menu.addAction(act_open)
        menu.addAction(act_exit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray)
        self.tray.show()

        # Global shortcut to open (best-effort: works when app focused)
        open_shortcut = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Shift+L"), self.window)
        open_shortcut.activated.connect(self.show_window)

        # Start in tray per spec
        self.window.hide()

        # Global system hotkey via keyboard module, in background thread
        self.hotkey_trigger.connect(self.show_window)
        threading.Thread(target=self._hotkey_worker, daemon=True).start()

    def _on_tray(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.show_window()

    def show_window(self) -> None:
        self.window.showFullScreen()
        self.window.raise_()
        self.window.activateWindow()

    def exit_app(self) -> None:
        self.tray.hide()
        self.app.quit()

    def _hotkey_worker(self) -> None:
        try:
            import keyboard
            while True:
                keyboard.wait('ctrl+shift+l')
                # Emit into Qt main thread
                self.hotkey_trigger.emit()
        except Exception:
            # Module missing or OS permissions unavailable
            return


def main() -> int:
    os.makedirs(VIDEOS_DIR, exist_ok=True)
    os.makedirs(ICONS_DIR, exist_ok=True)
    os.makedirs(SOUNDS_DIR, exist_ok=True)
    os.makedirs(SHORTCUTS_DIR, exist_ok=True)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    tray = TrayApp(app)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

