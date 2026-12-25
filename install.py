"""Установка в %LOCALAPPDATA%\\DeskSwarm вместе с движками экрана. Запускается из install.bat."""
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
DST = Path(os.environ["LOCALAPPDATA"]) / "DeskSwarm"
STARTUP = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
PROGRAMS = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
SUNSHINE = PROGRAMS / "Sunshine" / "sunshine.exe"
MOONLIGHT = PROGRAMS / "Moonlight Game Streaming" / "Moonlight.exe"


sys.path.insert(0, str(SRC / "deskswarm"))
from common import tr  # noqa: E402


def version(folder):
    text = (folder / "common.py").read_text(encoding="utf-8")
    return text.split('VERSION = "')[1].split('"')[0]


def engine(exe, package):
    """Ставит движок через winget, если его ещё нет."""
    if exe.exists():
        return
    print(tr(f"Ставлю {package} (скачивается через winget)…", f"Installing {package} (downloaded by winget)…"))
    subprocess.call(["winget", "install", "--id", package, "--exact",
                     "--accept-source-agreements", "--accept-package-agreements"])
    if not exe.exists():
        sys.exit(tr(f"ОШИБКА: {package} не установился.", f"ERROR: {package} was not installed."))


def set_sunshine_login():
    """Свой случайный логин Sunshine, чтобы агент сам вводил PIN. Нужно одно «Да» в окне Windows."""
    saved = DST / "sunshine.json"
    if saved.exists():
        return
    password = secrets.token_hex(16)
    print(tr("Настраиваю Sunshine. Прежний вход в его веб-страницу заменится; новый будет в",
             "Setting up Sunshine. Its old web login is replaced; the new one is stored in"), saved)
    script = f"& '{SUNSHINE}' --creds deskswarm {password}; if ($?) {{ Restart-Service SunshineService }}; exit $LASTEXITCODE"
    encoded = __import__("base64").b64encode(script.encode("utf-16-le")).decode()
    code = subprocess.call(["powershell", "-NoProfile", "-Command",
                            "exit (Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
                            f"-ArgumentList '-NoProfile','-EncodedCommand','{encoded}').ExitCode"])
    if code:
        print(tr("Sunshine не настроен: пару придётся сделать вручную", "Sunshine is not set up: pair by hand"),
              "(PIN: https://localhost:47990)")
        return
    saved.write_text(json.dumps({"user": "deskswarm", "password": password}), encoding="utf-8")


def main():
    new = version(SRC / "deskswarm")
    print(f"DeskSwarm {new}\n  1 — " + tr("Пульт (основной ПК)", "Panel (main PC)")
          + "\n  2 — " + tr("Агент (управляемая машина)", "Agent (controlled machine)"))
    choice = sys.argv[1] if len(sys.argv) > 1 else input(tr("Что ставим? ", "What to install? ")).strip()
    if choice not in ("1", "2"):
        sys.exit(tr("Отменено.", "Cancelled."))
    if choice == "1":
        try:
            import PySide6  # noqa: F401
        except ImportError:
            if input(tr("Нужен PySide6 (pip скачает с pypi.org, сотни МБ). Ставить? [д/н] ",
                        "PySide6 is needed (pip downloads it from pypi.org, hundreds of MB). Install? [y/n] ")
                     ).strip().lower() not in ("д", "y"):
                sys.exit(tr("Без PySide6 пульт не запустится.", "The panel cannot run without PySide6."))
            subprocess.check_call([sys.executable, "-m", "pip", "install", "--user", "PySide6"])
    shutil.copytree(SRC / "deskswarm", DST / "deskswarm", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    if version(DST / "deskswarm") != new:
        sys.exit(tr("ОШИБКА: новая версия не записалась. Закрой программу и повтори.",
                    "ERROR: the new version was not written. Close the program and retry."))
    shutil.copy(SRC / "deskswarm.ico", DST)
    python = Path(sys.executable).with_name("python.exe")
    if choice == "1":
        engine(MOONLIGHT, "MoonlightGameStreamingProject.Moonlight")
        launcher = Path.home() / "Desktop" / "DeskSwarm.bat"
        if not launcher.parent.is_dir():
            launcher = DST / "DeskSwarm.bat"
        line = f'start "" "{python.with_name("pythonw.exe")}" "{DST / "deskswarm" / "client.py"}"'
    else:
        engine(SUNSHINE, "LizardByte.Sunshine")
        set_sunshine_login()
        launcher = STARTUP / "DeskSwarmAgent.bat"
        # без окна: закрыть случайно нечего; python.exe тот же, правило брандмауэра остаётся
        line = f'start "" conhost.exe --headless "{python}" "{DST / "deskswarm" / "agent.py"}" --hidden'
    launcher.write_text(f"@echo off\n{line}\n", encoding="oem")
    print(tr("Установлено", "Installed") + f": {new}\n" + tr("Запуск", "Launcher") + f": {launcher}")
    if choice == "2":
        import agent
        agent.ROOT = DST  # ключ создаётся в установленной копии, а не в папке установщика
        key = agent.load_key()
        print(tr("Ключ для пульта:", "Key for the panel:"), " ".join(key[i:i + 4] for i in range(0, 20, 4)))
        print(tr("Агент работает без окна и стартует вместе с Windows. Брандмауэр спросит — разреши только «Частные сети»",
                 "The agent runs without a window and starts with Windows. When the firewall asks, allow Private networks only"))
        print(tr("(сеть на этой машине должна быть помечена как «Частная»).",
                 "(the network on this machine must be marked Private)."))
        os.startfile(launcher)


if __name__ == "__main__":
    main()
