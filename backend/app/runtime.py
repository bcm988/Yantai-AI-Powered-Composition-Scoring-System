import sys
from pathlib import Path


FROZEN = getattr(sys, "frozen", False)
APP_ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[2]
ASSET_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT))
