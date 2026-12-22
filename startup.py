"""Opt-in Windows sign-in launch for the current checkout and user only."""
import argparse
import subprocess
from pathlib import Path

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "VigilLocalDashboard"
ROOT = Path(__file__).resolve().parent


def configure(reg, action, root=ROOT):
    python = root / ".venv" / "Scripts" / "pythonw.exe"
    server = root / "dashboard_api.py"
    command = subprocess.list2cmdline([str(python), str(server)])
    rights = reg.KEY_READ if action == "status" else reg.KEY_READ | reg.KEY_SET_VALUE
    with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN, 0, rights) as key:
        try:
            existing, kind = reg.QueryValueEx(key, NAME)
        except FileNotFoundError:
            existing = None
        if existing is not None and (existing != command or kind != reg.REG_SZ):
            raise ValueError("Another startup entry uses this name. Leave it unchanged.")
        if action == "enable" and existing is None:
            if len(command) > 260 or not all(p.is_file() for p in
                    (python, server, root / "dashboard" / "dist" / "index.html")):
                raise ValueError("Check the path length, virtual environment and dashboard build.")
            reg.SetValueEx(key, NAME, 0, reg.REG_SZ, command)
            return "Enabled"
        if action == "disable" and existing is not None:
            reg.DeleteValue(key, NAME)
            return "Disabled"
        return "Enabled" if existing else "Disabled"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "enable", "disable"], default="status", nargs="?")
    args = parser.parse_args()
    try:
        import winreg
        print(configure(winreg, args.action))
    except (ImportError, OSError, ValueError) as exc:
        parser.error(str(exc))
