#!/usr/bin/python3
"""Extract all wheel files in SRC into DEST (wheels are plain zip archives)."""
import sys
import zipfile
from pathlib import Path

src, dest = Path(sys.argv[1]), Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=True)
for wheel in sorted(src.glob("*.whl")):
    with zipfile.ZipFile(wheel) as z:
        z.extractall(dest)
    print("unpacked", wheel.name)
