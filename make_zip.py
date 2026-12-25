"""Собирает dist/DeskSwarm-Setup-<версия>.zip (install.bat + payload/)."""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "deskswarm"))
from common import VERSION

out = ROOT / "dist" / f"DeskSwarm-Setup-{VERSION}.zip"
out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for name in ("install.bat", "AGENT.bat"):
        bat = (ROOT / name).read_text(encoding="utf-8")
        z.writestr(f"DeskSwarm-Setup/{name}", bat.replace("\r\n", "\n").replace("\n", "\r\n"))
    for f in [ROOT / "install.py", ROOT / "deskswarm.ico", *sorted((ROOT / "deskswarm").glob("*.py"))]:
        z.write(f, f"DeskSwarm-Setup/payload/{f.relative_to(ROOT).as_posix()}")
print(out, len(zipfile.ZipFile(out).namelist()), "files")
