import sys
from pathlib import Path

GENERATORS = Path(__file__).resolve().parents[2]
if str(GENERATORS) not in sys.path:
    sys.path.insert(0, str(GENERATORS))
