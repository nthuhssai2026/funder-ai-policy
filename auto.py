#!/usr/bin/env python3
"""供 Windows 工作排程器呼叫：檢查、取代、重建網頁，過程寫入 auto.log。"""
import os, subprocess, sys
from datetime import datetime
from pathlib import Path
B = Path(__file__).resolve().parent
with (B / "auto.log").open("a", encoding="utf-8") as f:
    f.write(f"\n== {datetime.now():%Y-%m-%d %H:%M}\n"); f.flush()
    for s in ("crawler/crawl.py", "build.py"):
        if subprocess.run([sys.executable, str(B / s)], stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}).returncode: sys.exit(1)
