"""Агент на управляемой машине: отвечает на поиск и принимает файлы. Только стандартная библиотека."""
import base64
import ctypes
import hmac
import json
import logging
import os
import secrets
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

from common import HELLO, PORT, ROOT, VERSION, collect, manifest, receive, send_files, setup_log, sign, tr, vet

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def sunshine_api(method, path, body=None):
    """Локальный web-API Sunshine; логин и пароль кладёт установщик в sunshine.json."""
    cred = json.loads((ROOT / "sunshine.json").read_text(encoding="utf-8"))
    auth = base64.b64encode(f"{cred['user']}:{cred['password']}".encode()).decode()
    req = urllib.request.Request(f"https://127.0.0.1:47990{path}", method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"})
    # сертификат Sunshine самоподписанный, а соединение не выходит за пределы машины
    with urllib.request.urlopen(req, timeout=60, context=ssl._create_unverified_context()) as answer:
        return json.load(answer)


def submit_pin(pin, name, api=sunshine_api, wait=20):
    """Ждёт запрос на пару от Moonlight и вводит за человека PIN."""
    # две записи с одним сертификатом Sunshine не принимает ни по одной, поэтому старую убираем
    for old in api("GET", "/api/clients/list").get("named_certs", []):
        if old.get("name") == name:
            api("POST", "/api/clients/unpair", {"uuid": old["uuid"]})
    end = time.monotonic() + wait
    while True:
        pending = api("GET", "/api/pin").get("pairings", [])
        if pending:
            body = {"pairing_id": pending[-1]["id"], "pin": pin, "name": name}
            return bool(api("POST", "/api/pin", body).get("status"))
        if time.monotonic() > end:
            return False
        time.sleep(0.5)


def load_key():
    path = ROOT / "key.txt"
    if not path.exists():
        path.write_text(secrets.token_hex(10), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def screen_size():
    return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)


def desktop_dir():
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)  # учитывает перенос в OneDrive
    return Path(buf.value)


def folder_at(fx, fy):
    """Открытая папка Проводника под точкой (доли экрана), иначе рабочий стол."""
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    w, h = screen_size()
    hwnd = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(fx * w), int(fy * h))), 2)
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    if name.value == "CabinetWClass":
        # shortcut: при нескольких вкладках Проводника берётся первая; нужна активная — через UI Automation
        script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; (New-Object -ComObject Shell.Application)"
                  f".Windows() | ? {{ $_.HWND -eq {int(hwnd)} }} | % {{ $_.Document.Folder.Self.Path }}")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                             encoding="utf-8", timeout=20, creationflags=NO_WINDOW).stdout.splitlines()
        if out and Path(out[0]).is_dir():
            return Path(out[0])
    return desktop_dir()


def grab_selection(fx, fy):
    """Мышь с зажатой кнопкой ушла за окно: если тащили из списка файлов — отменяем и берём выделенное."""
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = user32.GetAncestor.restype = user32.GetParent.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    def class_of(hwnd):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        return name.value

    w, h = screen_size()
    under = user32.WindowFromPoint(wintypes.POINT(int(fx * w), int(fy * h)))
    node = under
    while node and class_of(node) != "SHELLDLL_DefView":  # заголовки окон и чужие программы отсеиваем
        node = user32.GetParent(node)
    if not node:
        return []
    for up in (0, 2):  # Esc отменяет перетаскивание, пока файл не уронили у края экрана
        user32.keybd_event(0x1B, 0, up, 0)
    root = user32.GetAncestor(under, 2)
    return selected_in(int(root) if class_of(root) == "CabinetWClass" else 0)


def selected_in(hwnd):
    """Выделенные файлы в окне Проводника, при hwnd=0 — на рабочем столе."""
    # shortcut: при нескольких вкладках берётся первая с выделением
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $s = New-Object -ComObject Shell.Application; "
              + (f"$s.Windows() | ? {{ $_.HWND -eq {hwnd} }}" if hwnd else "$s.Windows().FindWindowSW(0, 0, 8, [ref]0, 1)")
              + " | % { $_.Document.SelectedItems() } | % { $_.Path }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                         encoding="utf-8", timeout=20, creationflags=NO_WINDOW).stdout.splitlines()
    return [p for p in out if Path(p).exists()]  # «Этот компьютер», корзина и т.п. — не файлы


class Handler(socketserver.StreamRequestHandler):
    timeout = 120

    def answer(self, **data):
        self.wfile.write(json.dumps(data).encode() + b"\n")
        self.wfile.flush()

    def handle(self):
        try:
            self.serve()
        except Exception as e:
            logging.exception("ошибка от %s", self.client_address[0])
            try:
                self.answer(ok=False, error=str(e))
            except OSError:
                pass

    def serve(self):
        key, nonce = self.server.key, secrets.token_hex(16).encode()
        self.wfile.write(nonce + b"\n")
        raw = self.rfile.readline(4_000_000)
        mac = self.rfile.readline(100).strip()
        if not hmac.compare_digest(mac, sign(key, nonce, raw).encode()):
            raise PermissionError(tr("неверный ключ", "wrong key"))
        head = json.loads(raw)
        if head["cmd"] == "info":
            w, h = self.server.screen()
            return self.answer(ok=True, width=w, height=h, version=VERSION)
        if head["cmd"] == "pin":
            paired = self.server.pair(str(head["pin"]), str(head.get("name") or "DeskSwarm")[:100])
            logging.info("пара с %s: %s", self.client_address[0], paired)
            return self.answer(ok=True, paired=paired)
        if head["cmd"] == "grab":
            self.server.grabbed = self.server.grab(float(head["fx"]), float(head["fy"]))
            logging.info("захват для %s: %s", self.client_address[0], self.server.grabbed)
            return self.answer(ok=True, count=len(self.server.grabbed), names=[Path(p).name for p in self.server.grabbed])
        if head["cmd"] == "get":
            # отдаём только то, что пользователь сам выделил и вытащил за окно (grab), не любой путь
            files, self.server.grabbed = collect(self.server.grabbed), []
            listing = manifest(files)
            self.answer(ok=True, files=listing)
            digest = send_files(self.wfile, files, listing)
            self.wfile.write(sign(key, nonce, raw, b"get", digest).encode() + b"\n")
            return
        if head["cmd"] != "put":
            raise ValueError(tr("неизвестная команда", "unknown command"))
        dest = self.server.folder(float(head.get("fx", -1)), float(head.get("fy", -1)))
        files = vet(head["files"], dest)
        self.answer(ok=True)
        saved = receive(self.rfile, files, dest, lambda digest: sign(key, nonce, raw, digest))
        logging.info("принято от %s: %s", self.client_address[0], saved)
        print(tr("Получено:", "Received:"), *saved, sep="\n  ")
        self.answer(ok=True, saved=saved)


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, address, key, folder=folder_at, screen=screen_size, pair=submit_pin, grab=grab_selection):
        self.key, self.folder, self.screen, self.pair = key, folder, screen, pair
        self.grab, self.grabbed = grab, []
        super().__init__(address, Handler)


def ethernet_mac():
    script = "(Get-NetAdapter -Physical | ? { $_.MediaType -eq '802.3' } | select -First 1).MacAddress"
    try:
        return subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                              text=True, timeout=30, creationflags=NO_WINDOW).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def discovery(mac):
    reply = json.dumps({"name": socket.gethostname(), "mac": mac, "version": VERSION}).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", PORT))
        while True:
            try:
                data, addr = s.recvfrom(64)
                if data == HELLO:
                    s.sendto(reply, addr)
            except OSError:
                logging.exception("поиск")


def main():
    setup_log("agent")
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # иначе координаты экрана масштабированы
    key, mac = load_key(), ethernet_mac()
    threading.Thread(target=discovery, args=(mac,), daemon=True).start()
    with Server(("", PORT), key) as server:
        shown = " ".join(key[i:i + 4] for i in range(0, 20, 4))
        print(f"DeskSwarm {tr('Агент', 'Agent')} {VERSION}\n{tr('Ключ для пульта', 'Key for the panel')}: {shown}")
        print(tr(f"Открыт порт {PORT} (TCP и UDP) для локальной сети. MAC кабеля: {mac or 'не найден'}",
                 f"Port {PORT} (TCP and UDP) is open to the local network. Wired MAC: {mac or 'not found'}"))
        print(tr("Окно можно свернуть. Закроешь — пульт перестанет видеть эту машину.",
                 "You may minimise this window. If you close it, the panel loses this machine."))
        sys.stdout.flush()
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except OSError as e:
        print(tr("Не запустился:", "Failed to start:"), e, tr("(возможно, агент уже работает)", "(is it already running?)"))
        if "--hidden" not in sys.argv:  # без окна паузу некому нажать
            os.system("pause")
