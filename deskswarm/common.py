"""Общее для пульта и агента: версия, порт, подпись, отправка файлов."""
import ctypes
import hashlib
import hmac
import json
import logging
import os
import shutil
import socket
import tempfile
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

VERSION = "0.4.0"
PORT = 47555  # TCP — команды и файлы, UDP — поиск
HELLO = b"DESKSWARM1?"
CHUNK = 1 << 20
ROOT = Path(__file__).resolve().parent.parent
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10))}


def ui_russian():
    """Русский интерфейс на ru/uk/be Windows, иначе английский. DESKSWARM_LANG=ru|en перекрывает."""
    forced = os.environ.get("DESKSWARM_LANG", "")
    if forced:
        return forced.lower() == "ru"
    return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF in (0x19, 0x22, 0x23)


RUSSIAN = ui_russian()


def tr(ru, en):
    return ru if RUSSIAN else en


def setup_log(name):
    handler = RotatingFileHandler(ROOT / f"{name}.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[handler])


def sign(key, *parts):
    return hmac.new(key.encode(), b"".join(parts), hashlib.sha256).hexdigest()


def norm_key(text):
    return "".join(c for c in text.lower() if c in "0123456789abcdef")


def local_ips():
    ips = socket.gethostbyname_ex(socket.gethostname())[2]
    return [ip for ip in ips if not ip.startswith("127.")] or ["0.0.0.0"]


def collect(paths):
    """[(абсолютный путь, относительное имя через '/')] для файлов и папок."""
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            # shortcut: пустые папки не переносятся, добавить записи-каталоги, если понадобятся
            out += [(f, f.relative_to(p.parent).as_posix()) for f in sorted(p.rglob("*")) if f.is_file()]
        else:
            out.append((p, p.name))
    return out


def safe_parts(rel):
    """Части пути с другой стороны; всё, что может выйти из папки назначения, отклоняется."""
    parts = rel.split("/")
    for p in parts:
        if (p in ("", ".", "..") or any(c in p for c in '\\:*?"<>|') or p != p.rstrip(". ")
                or p.split(".")[0].upper() in RESERVED or any(ord(c) < 32 for c in p)):
            raise ValueError(tr("недопустимое имя", "invalid name") + f": {rel!r}")
    return parts


def free_name(folder, name):
    target, stem, suffix, n = folder / name, Path(name).stem, Path(name).suffix, 2
    while target.exists():
        target, n = folder / f"{stem} ({n}){suffix}", n + 1
    return target


def manifest(files):
    return [{"path": rel, "size": f.stat().st_size} for f, rel in files]


def send_files(io, files, listing, progress=None):
    """Пишет содержимое файлов в поток и возвращает их общий хэш."""
    digest, sent, total = hashlib.sha256(), 0, sum(f["size"] for f in listing)
    for (path, _), meta in zip(files, listing):
        left = meta["size"]
        with open(path, "rb") as fh:
            while left:
                block = fh.read(min(CHUNK, left))
                if not block:
                    raise RuntimeError(tr("файл изменился во время отправки", "file changed while sending") + f": {path}")
                io.write(block)
                digest.update(block)
                left -= len(block)
                sent += len(block)
                if progress:
                    progress(sent, total)
    return digest.digest()


def vet(listing, dest):
    """Проверка списка до приёма: имена не выходят из папки, место есть."""
    files = [(safe_parts(f["path"]), int(f["size"])) for f in listing]
    if sum(size for _, size in files) > shutil.disk_usage(dest).free:
        raise OSError(tr("на диске назначения не хватает места", "not enough space on the destination disk"))
    return files


def receive(io, files, dest, signature, progress=None):
    """Принимает проверенные vet() файлы в dest. signature(digest) — ожидаемая подпись в конце."""
    total, got = sum(size for _, size in files), 0
    digest = hashlib.sha256()
    # всё сначала во временную папку рядом: оборванная или поддельная передача не оставит следов
    with tempfile.TemporaryDirectory(prefix=".deskswarm-", dir=dest) as tmp:
        for parts, size in files:
            path = Path(tmp, *parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "xb") as fh:
                while size:
                    block = io.read(min(CHUNK, size))
                    if not block:
                        raise ConnectionError(tr("передача оборвалась", "transfer interrupted"))
                    fh.write(block)
                    digest.update(block)
                    size -= len(block)
                    got += len(block)
                    if progress:
                        progress(got, total)
        if not hmac.compare_digest(io.readline(100).strip(), signature(digest.digest()).encode()):
            raise ValueError(tr("файлы повреждены в пути", "files were damaged in transit"))
        saved = []
        for item in sorted(Path(tmp).iterdir()):
            target = free_name(dest, item.name)
            item.rename(target)
            saved.append(str(target))
    return saved


@contextmanager
def session(host, key, header, port):
    """Подписанная команда агенту: поток, nonce, отправленная строка и чтение ответа."""
    raw = json.dumps(header).encode() + b"\n"
    with socket.create_connection((host, port), timeout=10) as s, s.makefile("rwb") as io:
        s.settimeout(120)

        def reply():
            answer = json.loads(io.readline() or b"{}")
            if not answer.get("ok"):
                raise RuntimeError(answer.get("error", tr("агент оборвал связь", "the agent dropped the connection")))
            return answer

        nonce = io.readline().strip()
        io.write(raw + sign(key, nonce, raw).encode() + b"\n")
        io.flush()
        yield io, nonce, raw, reply


def request(host, key, header, files=(), progress=None, port=PORT):
    """Одна команда агенту. files — из collect(). Возвращает ответ агента."""
    header = dict(header, files=manifest(files))
    with session(host, key, header, port) as (io, nonce, raw, reply):
        answer = reply()
        if header["cmd"] != "put":
            return answer
        digest = send_files(io, files, header["files"], progress)
        io.write(sign(key, nonce, raw, digest).encode() + b"\n")
        io.flush()
        return reply()


def fetch(host, key, dest, progress=None, port=PORT):
    """Забирает файлы, перед этим захваченные командой grab."""
    with session(host, key, {"cmd": "get"}, port) as (io, nonce, raw, reply):
        listing = reply()["files"]
        return receive(io, vet(listing, dest), dest, lambda digest: sign(key, nonce, raw, b"get", digest), progress)
