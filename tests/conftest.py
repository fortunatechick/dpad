import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DPAD_DRY_RUN"] = "1"                         # tests never act on the PC
os.environ["DPAD_DATA_DIR"] = tempfile.mkdtemp(prefix="dpad-test-")
os.environ["DPAD_CONFIG_DIR"] = tempfile.mkdtemp(prefix="dpad-test-")
os.environ.pop("DPAD_LAYOUT", None)
