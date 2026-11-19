import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Tests never call the paid API: force the offline extractor unless a test opts in.
os.environ.setdefault("EXTRACTOR", "rules")
