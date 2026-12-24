"""The real page against the real server. The page runs in jsdom: `npm install --prefix tests/e2e` gets it, or set JSDOM_FROM."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "unit"))
from api.conftest import app, factory, made, served, talk  # noqa: E402, F401
