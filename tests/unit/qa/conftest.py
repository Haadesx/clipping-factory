import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "editing"))
sys.path.append(str(HERE.parents[2] / "scripts" / "fixtures"))   # last: it has a build.py too
