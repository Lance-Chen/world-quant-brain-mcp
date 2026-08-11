"""Install this repository's declared Python dependencies and Playwright Chromium."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / "requirements.txt"


def run(command: list[str]) -> None:
    print("+", " ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> int:
    if not REQUIREMENTS.is_file():
        raise FileNotFoundError(f"Missing dependency declaration: {REQUIREMENTS}")
    run([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    run([sys.executable, "-m", "playwright", "install", "chromium"])
    print("Dependencies installed from requirements.txt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
