#!/usr/bin/env python3
import subprocess, sys
from pathlib import Path
B = Path(__file__).resolve().parent
JOBS = {"1": ("追蹤官方網址並重建網頁", ["crawler/crawl.py", "build.py"]), "2": ("只重建網頁（改過資料後）", ["build.py"]), "3": ("啟動網頁與問答後台", ["server/server.py"]),
        "4": ("變動已核對完畢，清除待核對標示", ["crawler/crawl.py --reviewed", "build.py"])}
while True:
    print("\n國際補助機構 AI 規範資料庫")
    for k, (n, _) in JOBS.items(): print(f"  {k}. {n}")
    print("  0. 離開")
    c = input("請輸入數字：").strip()
    if c == "0": break
    if c not in JOBS: print("請輸入 0 到 4。"); continue
    try:
        for s in JOBS[c][1]:
            if subprocess.run([sys.executable, str(B / s.split()[0]), *s.split()[1:]]).returncode: print(f"{s} 執行失敗。"); break
    except KeyboardInterrupt: print("\n已停止。")
