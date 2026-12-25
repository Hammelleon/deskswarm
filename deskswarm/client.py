"""Пульт: поиск машин, плитки Moonlight, перетаскивание файлов."""
import ctypes
import json
import logging
import math
import secrets
import socket
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from agent import folder_at, screen_size
from common import HELLO, PORT, ROOT, VERSION, collect, local_ips, norm_key, request, setup_log, fetch, tr

CONFIG = ROOT / "config.json"
MOONLIGHT = r"C:\Program Files\Moonlight Game Streaming\Moonlight.exe"
ZONES = [(tr("Весь монитор", "Whole monitor"), 0, 1), (tr("Левая половина", "Left half"), 0, 0.5),
         (tr("Правая половина", "Right half"), 0.5, 0.5)]
user32 = ctypes.windll.user32
user32.WindowFromPoint.restype = user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def tile_rects(area, n):
    """Делит область (x, y, w, h) на n ячеек сеткой."""
    x, y, w, h = area
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    cw, ch = w // cols, h // rows
    return [(x + i % cols * cw, y + i // cols * ch, cw, ch) for i in range(n)]


def fit(rect, aw, ah):
    """Наибольший прямоугольник с пропорциями aw:ah по центру rect."""
    x, y, w, h = rect
    scale = min(w / aw, h / ah)
    fw, fh = round(aw * scale), round(ah * scale)
    return x + (w - fw) // 2, y + (h - fh) // 2, fw, fh


def monitors(full=False):
    """Рабочие (или полные) области мониторов в физических пикселях, слева направо."""
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("full", wintypes.RECT), ("work", wintypes.RECT),
                    ("flags", wintypes.DWORD)]

    def add(handle, *_):
        info = Info(size=ctypes.sizeof(Info))
        user32.GetMonitorInfoW(wintypes.HMONITOR(handle), ctypes.byref(info))
        r = info.full if full else info.work
        found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    user32.EnumDisplayMonitors(None, None, proc(add), 0)
    return sorted(found)


def window_of(pid, cls="SDL_app"):
    """Окно с картинкой. Класс важен: сначала Moonlight показывает окно загрузки, это не оно."""
    found = []

    def check(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(wintypes.HWND(hwnd), name, 64)
        if owner.value == pid and name.value == cls and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            found.append(hwnd)
        return True

    user32.EnumWindows(ENUM(check), 0)
    return found[0] if found else None


def client_rect(hwnd):
    """Внутренняя часть окна в экранных пикселях."""
    r, p = wintypes.RECT(), wintypes.POINT()
    user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r))
    user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(p))
    return p.x, p.y, r.right, r.bottom


def discover(wait=1.0):
    socks = []
    for ip in local_ips():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0))
            s.sendto(HELLO, ("255.255.255.255", PORT))
            s.settimeout(0.05)
            socks.append(s)
        except OSError:
            s.close()
    found, end = {}, time.monotonic() + wait
    while socks and time.monotonic() < end:
        for s in socks:
            try:
                data, addr = s.recvfrom(1024)
                info = json.loads(data)
                found[str(info["name"])] = {"ip": addr[0], "mac": str(info.get("mac", ""))}
            except (OSError, ValueError, KeyError):
                pass
    for s in socks:
        s.close()
    return found


def wake(mac):
    packet = b"\xff" * 6 + bytes.fromhex(mac.replace("-", "").replace(":", "")) * 16
    for ip in local_ips():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0))
            s.sendto(packet, ("255.255.255.255", 9))


class Overlay(QWidget):
    """Полупрозрачная зона поверх плитки: появляется только во время перетаскивания."""

    def __init__(self, app, name):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.app, self.name = app, name
        self.setAcceptDrops(True)
        self.setWindowOpacity(0.55)
        layout = QVBoxLayout(self)
        label = QLabel(tr(f"Отпусти — уедет на {name}", f"Release to send to {name}"), alignment=Qt.AlignCenter, wordWrap=True)
        label.setStyleSheet("font-size: 28pt; font-weight: bold;")
        layout.addWidget(label)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        pos = e.position()
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        e.acceptProposedAction()
        self.hide()
        self.app.send(self.name, paths, pos.x() / self.width(), pos.y() / self.height())


class MachineList(QListWidget):
    """Файл можно бросить и прямо на строку машины — уедет на её рабочий стол."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item:
            e.acceptProposedAction()
            self.app.send(item.data(Qt.UserRole), [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


class Main(QWidget):
    found = Signal(dict)
    progress = Signal(int)
    status = Signal(str)
    screens = Signal(dict)
    paired = Signal()
    carry = Signal(str)

    def __init__(self):
        super().__init__()
        self.cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
        self.machines = self.cfg.setdefault("machines", {})
        self.online, self.tiles, self.busy = set(), {}, False
        self.pressed, self.origin, self.drop = False, None, (0, 0)
        self.setWindowTitle(f"DeskSwarm {VERSION}")
        self.resize(760, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Отметь машины галочками. Файл можно бросить на строку машины.",
                                   "Tick the machines. You can drop a file onto a machine's row."), wordWrap=True))
        self.list = MachineList(self)
        layout.addWidget(self.list)
        self.monitor, self.zone = QComboBox(), QComboBox()
        for i, (_, _, w, h) in enumerate(monitors()):
            self.monitor.addItem(tr("Монитор", "Monitor") + f" {i + 1} ({w}×{h})")
        self.zone.addItems([zone[0] for zone in ZONES])
        self.monitor.setCurrentIndex(min(self.cfg.get("monitor", 0), self.monitor.count() - 1))
        zone = self.cfg.get("zone", 0)  # до 0.4.0 тут лежало название по-русски
        self.zone.setCurrentIndex(zone if isinstance(zone, int) else
                                  {"Левая половина": 1, "Правая половина": 2}.get(zone, 0))
        self.frameless = QCheckBox(tr("Без рамки", "No frame"))
        self.frameless.setChecked(self.cfg.get("frameless", False))
        self.bar = QProgressBar()
        self.note = QLabel(wordWrap=True)
        for row in ([(tr("Найти в сети", "Find"), self.search), (tr("Ввести ключ", "Enter key"), self.pair),
                     (tr("Разбудить", "Wake"), self.wake_selected)],
                    [self.monitor, self.zone, self.frameless],
                    [(tr("Показать экраны", "Show screens"), self.show_screens),
                     (tr("Закрыть экраны", "Close screens"), self.close_screens),
                     (tr("Отправить файлы…", "Send files…"), self.pick_files)]):
            line = QHBoxLayout()
            for item in row:
                if isinstance(item, tuple):
                    button = QPushButton(item[0])
                    button.clicked.connect(item[1])
                    line.addWidget(button)
                else:
                    line.addWidget(item)
            layout.addLayout(line)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        self.found.connect(self.on_found)
        self.progress.connect(self.bar.setValue)
        self.status.connect(self.note.setText)
        self.ghost = QLabel(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.ghost.setStyleSheet("background: #202428; color: white; padding: 8px 14px; border: 1px solid #6cf;")
        self.carry.connect(self.on_carry)
        self.screens.connect(self.open_tiles)
        self.paired.connect(lambda: (self.save(), self.refresh()))
        self.timer = QTimer(self, interval=50)
        self.timer.timeout.connect(self.watch_drag)
        self.timer.start()
        for changed in (self.monitor.currentIndexChanged, self.zone.currentIndexChanged, self.frameless.toggled):
            changed.connect(self.relayout)
        self.refresh()
        self.search()

    # --- список машин
    def save(self):
        self.cfg["monitor"], self.cfg["zone"] = self.monitor.currentIndex(), self.zone.currentIndex()
        self.cfg["frameless"] = self.frameless.isChecked()
        CONFIG.write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def refresh(self):
        checked = set(self.checked())
        self.list.clear()
        for name, m in self.machines.items():
            state = tr("в сети", "online") if name in self.online else tr("не видно", "not seen")
            keyed = "" if m.get("key") else tr(", нужен ключ", ", key needed")
            item = QListWidgetItem(f"{name} — {m['ip']} — {state}{keyed}")
            item.setData(Qt.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if name in checked else Qt.Unchecked)
            self.list.addItem(item)

    def checked(self):
        items = [self.list.item(i) for i in range(self.list.count())]
        return [i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked]

    def selected(self):
        names = self.checked()
        if not names and self.list.currentItem():
            names = [self.list.currentItem().data(Qt.UserRole)]
        if not names:
            self.status.emit(tr("Сначала отметь машину в списке.", "Tick a machine in the list first."))
        return names

    def background(self, job):
        def run():
            try:
                job()
            except Exception as e:
                logging.exception("ошибка")
                self.status.emit(tr("Ошибка", "Error") + f": {e}")
        threading.Thread(target=run, daemon=True).start()

    def search(self):
        self.status.emit(tr("Ищу машины…", "Looking for machines…"))
        self.background(lambda: self.found.emit(discover()))

    def on_found(self, found):
        self.online = set(found)
        for name, info in found.items():
            entry = self.machines.setdefault(name, {})
            entry["ip"] = info["ip"]
            entry["mac"] = info["mac"] or entry.get("mac", "")
        self.save()
        self.refresh()
        self.status.emit(tr(f"Найдено в сети: {len(found)}", f"Found: {len(found)}") if found else
                         tr("Никого не нашёл. На машине запущен агент? Брандмауэр разрешил частную сеть?",
                            "Nothing found. Is the agent running there? Did the firewall allow the private network?"))

    def pair(self):
        names = self.selected()
        if not names:
            return
        text, ok = QInputDialog.getText(self, tr("Ключ", "Key"), tr(f"Ключ агента на {names[0]} (его показал установщик):",
                                                          f"Agent key of {names[0]} (shown by the installer):"))
        if not ok:
            return
        key, entry = norm_key(text), self.machines[names[0]]

        def check():
            request(entry["ip"], key, {"cmd": "info"})
            entry["key"] = key
            self.paired.emit()
            self.status.emit(tr(f"{names[0]}: ключ принят, связываю экран…", f"{names[0]}: key accepted, pairing the screen…"))
            self.status.emit(f"{names[0]}: {self.pair_screen(entry['ip'], key)}")
        self.background(check)

    def pair_screen(self, ip, key):
        """Пара Moonlight ↔ Sunshine без участия человека: PIN придумываем сами, агент вводит его в Sunshine."""
        moonlight = self.cfg.get("moonlight", MOONLIGHT)
        if not Path(moonlight).exists():
            return tr("ключ принят. Moonlight не найден, экран не связан.", "key accepted. Moonlight not found, screen not paired.")
        pin = f"{secrets.randbelow(10000):04}"
        proc = subprocess.Popen([moonlight, "pair", ip, "--pin", pin])
        try:
            paired = request(ip, key, {"cmd": "pin", "pin": pin, "name": socket.gethostname()})["paired"]
            time.sleep(8)  # Moonlight пишет пару на диск с задержкой; убить раньше — пара пропадёт
        except (OSError, RuntimeError) as e:
            logging.exception("пара")
            return tr("ключ принят, но экран не связан", "key accepted, but the screen is not paired") + f": {e}"
        finally:
            subprocess.run(["taskkill", "/PID", str(proc.pid)], capture_output=True, creationflags=0x08000000)  # мягко
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        return (tr("ключ принят, экран связан.", "key accepted, screen paired.") if paired else
                tr("ключ принят. Новой пары не понадобилось или не вышло.", "key accepted. Pairing was not needed or failed."))

    def is_paired(self, ip):
        try:  # list выходит с ошибкой, если этот Moonlight с машиной не сопряжён
            return subprocess.run([self.cfg.get("moonlight", MOONLIGHT), "list", ip], capture_output=True,
                                  timeout=30).returncode == 0
        except subprocess.TimeoutExpired:
            return True  # не знаем — пусть Moonlight сам скажет

    def wake_selected(self):
        for name in self.selected():
            mac = self.machines[name].get("mac")
            if mac:
                wake(mac)
                self.status.emit(tr(f"{name}: сигнал пробуждения отправлен.", f"{name}: wake signal sent."))
            else:
                self.status.emit(tr(f"{name}: не знаю MAC кабеля — найди машину хоть раз, пока она не спит.",
                                    f"{name}: wired MAC unknown — find the machine once while it is awake."))

    # --- передача
    def pick_files(self):
        names = self.selected()
        if names:
            paths, _ = QFileDialog.getOpenFileNames(self, tr("Файлы для", "Files for") + f" {names[0]}")
            self.send(names[0], paths)

    def send(self, name, paths, fx=-1.0, fy=-1.0):
        entry = self.machines.get(name, {})
        if not paths:
            return
        if not entry.get("key"):
            return self.status.emit(tr(f"{name}: сначала «Ввести ключ».", f"{name}: use “Enter key” first."))
        if self.busy:
            return self.status.emit(tr("Дождись конца текущей передачи.", "Wait for the current transfer to finish."))
        self.busy = True

        def job():
            started, last = time.monotonic(), [-1]

            def step(sent, total):
                percent = sent * 100 // total
                if percent != last[0]:
                    last[0] = percent
                    self.progress.emit(percent)
            try:
                files = collect(paths)
                self.status.emit(tr(f"Отправляю на {name}: {len(files)} файл(ов)…", f"Sending {len(files)} file(s) to {name}…"))
                done = request(entry["ip"], entry["key"], {"cmd": "put", "fx": fx, "fy": fy}, files, step)
                seconds = time.monotonic() - started
                self.progress.emit(100)
                self.status.emit(tr(f"Готово за {seconds:.1f} с: ", f"Done in {seconds:.1f} s: ") + ", ".join(done["saved"]))
                logging.info("отправлено на %s за %.1f с: %s", name, seconds, done["saved"])
            finally:
                self.busy = False
        self.background(job)

    # --- экраны
    def show_screens(self):
        names = self.selected()
        if not names:
            return
        if not Path(self.cfg.get("moonlight", MOONLIGHT)).exists():
            QMessageBox.warning(self, tr("Нет Moonlight", "No Moonlight"),
                                tr("Moonlight не найден. Поставь его или укажи путь в config.json (\"moonlight\").",
                                   "Moonlight not found. Install it or set its path in config.json (\"moonlight\").")
                                + "\nhttps://moonlight-stream.org")
            return
        self.save()

        def job():
            sizes = {}
            for name in names:
                m = self.machines[name]
                try:
                    info = request(m["ip"], m.get("key", ""), {"cmd": "info"})
                    m["size"] = [info["width"], info["height"]]
                    if not self.is_paired(m["ip"]):
                        self.status.emit(tr(f"{name}: пара слетела, связываю заново…", f"{name}: pairing lost, pairing again…"))
                        self.status.emit(f"{name}: {self.pair_screen(m['ip'], m.get('key', ''))}")
                except OSError:
                    # агент стартует после входа в Windows; экран нужен раньше, чтобы этот вход сделать
                    logging.info("%s: агент не отвечает, открываю экран без него", name)
                sizes[name] = tuple(m.get("size", (1920, 1080)))
            self.screens.emit(sizes)
        self.background(job)

    def open_tiles(self, sizes):
        _, start, part = ZONES[self.zone.currentIndex()]
        whole = self.frameless.isChecked() and part == 1
        x, y, w, h = monitors(full=whole)[self.monitor.currentIndex()]
        area = (x + int(w * start), y, int(w * part), h)
        self.save()  # запомнить размеры экранов для открытия без агента
        for name in [n for n in self.tiles if n not in sizes]:
            self.close_tile(name)
        for cell, (name, (rw, rh)) in zip(tile_rects(area, len(sizes)), sizes.items()):
            tile = self.tiles.get(name)
            if not tile or tile["proc"].poll() is not None:
                if tile:
                    tile["overlay"].deleteLater()
                proc = subprocess.Popen([self.cfg.get("moonlight", MOONLIGHT), "stream", self.machines[name]["ip"],
                                         "Desktop", "--display-mode", "windowed", "--resolution", f"{rw}x{rh}",
                                         "--absolute-mouse"])  # мышь свободно ходит между плитками
                tile = self.tiles[name] = {"proc": proc, "overlay": Overlay(self, name)}
            tile.update(cell=cell, size=(rw, rh))
            self.place(tile, attempts=40)

    def relayout(self):
        """Монитор, зона и рамка применяются к открытым экранам сразу."""
        sizes = {n: t["size"] for n, t in self.tiles.items() if t["proc"].poll() is None}
        if sizes:
            self.open_tiles(sizes)
        else:
            self.save()

    def place(self, tile, attempts, again=2):
        """Окно Moonlight появляется не сразу: ждём и ставим его в ячейку."""
        if tile["proc"].poll() is not None:
            return self.status.emit(tr("Moonlight закрылся. Пара с Sunshine сделана?", "Moonlight closed. Is it paired with Sunshine?"))
        hwnd = window_of(tile["proc"].pid)
        if not hwnd:
            if attempts:
                QTimer.singleShot(500, lambda: self.place(tile, attempts - 1, again))
            return
        user32.ShowWindow(wintypes.HWND(hwnd), 9)  # развернуть из свёрнутого
        x, y, w, h = tile["cell"]
        # без рамки окно не таскается — снял галочку, и заголовок с краями вернулись
        style, caption, sizing = user32.GetWindowLongW(wintypes.HWND(hwnd), -16), 0x00C00000, 0x00040000
        if not self.frameless.isChecked():
            style |= caption | sizing
        elif ZONES[self.zone.currentIndex()][2] == 1:  # на весь монитор: ни пикселя рамки
            style &= ~(caption | sizing)
        else:  # без заголовка, но края тянутся мышью
            style = style & ~caption | sizing
        user32.SetWindowLongW(wintypes.HWND(hwnd), -16, ctypes.c_long(style))
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0027)  # применить новый стиль
        outer = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(outer))
        _, _, cw, ch = client_rect(hwnd)
        bw, bh = outer.right - outer.left - cw, outer.bottom - outer.top - ch  # рамка и заголовок
        x, y, vw, vh = fit((x, y, w - bw, h - bh), *tile["size"])  # окно под картинку, без чёрных полей
        user32.SetWindowPos(hwnd, None, x, y, vw + bw, vh + bh, 0x0004)
        tile["last"] = (vw, vh)
        if again:  # пока поднимается поток, Moonlight может сам переставить окно
            QTimer.singleShot(2000, lambda: self.place(tile, 0, again - 1))

    def on_carry(self, text):
        """Ярлык «что везём» у курсора: файл с машины тащится и по экрану ПК."""
        self.ghost.setText(text)
        self.ghost.adjustSize()
        self.ghost.setVisible(bool(text))

    def keep_aspect(self):
        """После растягивания мышью подгоняем высоту под картинку, чтобы не было чёрных полос."""
        for tile in self.tiles.values():
            hwnd = window_of(tile["proc"].pid) if tile["proc"].poll() is None else None
            if not hwnd:
                continue
            _, _, cw, ch = client_rect(hwnd)
            rw, rh = tile["size"]
            want_w, want_h = cw, cw * rh // rw
            last = tile.get("last")
            if last and cw == last[0] and ch != last[1]:  # тянули верх или низ — ширина идёт за высотой
                want_w, want_h = ch * rw // rh, ch
            tile["last"] = (want_w, want_h)
            if cw and (abs(ch - want_h) > 2 or abs(cw - want_w) > 2):
                outer = wintypes.RECT()
                user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(outer))
                user32.SetWindowPos(hwnd, None, 0, 0, outer.right - outer.left - cw + want_w,
                                    outer.bottom - outer.top - ch + want_h, 0x0006)  # не двигать

    def watch_drag(self):
        """Кнопку зажали вне плитки и ведут на неё — показываем зону приёма."""
        down = bool(user32.GetAsyncKeyState(1) & 0x8000)
        if self.ghost.isVisible():
            at = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(at))
            user32.SetWindowPos(int(self.ghost.winId()), wintypes.HWND(-1), at.x + 18, at.y + 18, 0, 0, 0x0011)
        if not down:
            if self.pressed:
                end = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(end))
                self.drop = (end.x, end.y)  # где отпустили — пригодится передаче с машины на ПК
                QTimer.singleShot(300, self.keep_aspect)
                for tile in self.tiles.values():
                    QTimer.singleShot(300, tile["overlay"].hide)  # дать событию drop дойти
            self.pressed = False
            return
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        under = user32.GetAncestor(user32.WindowFromPoint(point), 2)
        windows = {window_of(t["proc"].pid): t for t in self.tiles.values() if t["proc"].poll() is None}
        windows.pop(None, None)  # Moonlight ещё не открыл окно
        if not self.pressed:
            self.pressed = True
            self.started_inside = under in windows
            self.origin = None
            if under in windows:
                x, y, w, h = fit(client_rect(under), *windows[under]["size"])
                fx, fy = (point.x - x) / w, (point.y - y) / h
                if 0 <= fx < 1 and 0 <= fy < 1:  # нажали по картинке, а не по заголовку
                    name = next(n for n, t in self.tiles.items() if t is windows[under])
                    self.origin = (under, name, fx, fy)
        elif self.origin and under != self.origin[0]:
            self.pull(*self.origin[1:])
            self.origin = None
        tile = windows.get(under)
        if tile and not self.started_inside and not tile["overlay"].isVisible():
            x, y, w, h = fit(client_rect(under), *tile["size"])
            tile["overlay"].show()
            user32.SetWindowPos(int(tile["overlay"].winId()), wintypes.HWND(-1), x, y, w, h, 0x0010)

    def pull(self, name, fx, fy):
        """Файлы с машины на ПК: кнопку зажали на картинке и вынесли мышь за окно."""
        entry = self.machines.get(name, {})
        if self.busy or not entry.get("key"):
            return
        self.busy = True
        tiles = {window_of(t["proc"].pid) for t in self.tiles.values() if t["proc"].poll() is None}

        def job():
            try:
                try:
                    got = request(entry["ip"], entry["key"], {"cmd": "grab", "fx": fx, "fy": fy})
                except OSError:
                    return self.status.emit(tr(f"{name}: агент не отвечает — файлы не передать. Перезагрузи машину.",
                                            f"{name}: the agent does not answer. Restart that machine."))
                count = got["count"]
                if not count:
                    return
                names = got.get("names") or [tr("файл", "file")]
                self.carry.emit(f"📄 {names[0]}" + (f"  +{count - 1}" if count > 1 else "") + f"  ← {name}")
                self.status.emit(tr(f"{name}: взял {count} шт. — отпусти там, куда положить.", f"{name}: picked {count} — release where you want it."))
                while self.pressed:
                    time.sleep(0.05)
                self.carry.emit("")
                px, py = self.drop
                if user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(px, py)), 2) in tiles:
                    return self.status.emit(tr("Вернул на картинку — не копирую.", "Returned to the screen — nothing copied."))
                w, h = screen_size()
                dest = folder_at(px / w, py / h)
                last = [-1]

                def step(got, total):
                    if total and got * 100 // total != last[0]:
                        last[0] = got * 100 // total
                        self.progress.emit(last[0])
                saved = fetch(entry["ip"], entry["key"], dest, step)
                self.progress.emit(100)
                self.status.emit(tr("С", "From") + f" {name}: " + ", ".join(saved))
                logging.info("получено с %s: %s", name, saved)
            finally:
                self.carry.emit("")
                self.busy = False
        self.background(job)

    def close_tile(self, name):
        tile = self.tiles.pop(name)
        tile["proc"].terminate()
        tile["overlay"].deleteLater()

    def close_screens(self):
        for name in list(self.tiles):
            self.close_tile(name)

    def closeEvent(self, e):
        self.save()
        self.close_screens()
        e.accept()


def main():
    setup_log("client")
    ctypes.windll.kernel32.CreateMutexW(None, False, "DeskSwarmPult")
    app = QApplication(sys.argv)
    if ctypes.windll.kernel32.GetLastError() == 183:  # пульт уже открыт
        QMessageBox.information(None, "DeskSwarm", tr("DeskSwarm уже запущен, смотри на панели задач.", "DeskSwarm is already running, see the taskbar."))
        return
    app.setWindowIcon(QIcon(str(ROOT / "deskswarm.ico")))
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MVSoftware.DeskSwarm")
    app.setStyleSheet("* { font-size: 15pt; }")
    window = Main()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
