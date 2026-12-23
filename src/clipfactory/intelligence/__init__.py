"""Which moments of a recording to cut. See docs/SELECTION.md."""
from .config import SelectConfig
from .selection import STAGE, Selection, fingerprints, select, select_detailed

__all__ = ["STAGE", "SelectConfig", "Selection", "fingerprints", "select", "select_detailed"]
