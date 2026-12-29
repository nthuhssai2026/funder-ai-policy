#!/usr/bin/env python3
import json, subprocess, sys
from pathlib import Path
B = Path(__file__).resolve().parent
TASK = "補助機構AI規範追蹤"
def py(*a): return subprocess.run([sys.executable, str(B / a[0]), *a[1:]]).returncode == 0
def number(msg):
    s = input(msg).strip()
    return int(s) if s.isdigit() else None

def check(): py("crawler/crawl.py") and py("build.py")
def full():
    for p in json.loads((B / "data/policies.json").read_text(encoding="utf-8"))["policies"]: print(f"  {p['id']}. {p['short']}")
    n = number("要重新對照的編號（0 為全部）：")
    if n is None: print("請輸入數字。"); return
    py("crawler/crawl.py", "--full", *([str(n)] if n else [])) and py("build.py")
def undo():
    f = B / "data/history.json"
    H = [e for e in json.loads(f.read_text(encoding="utf-8")) if not e["undone"]] if f.exists() else []
    if not H: print("沒有可還原的更新。"); return
    for e in H: print(f"  {e['no']}. {e['date']} {e['short']}：{e['reason']}")
    n = number("要還原的編號（0 為取消）：")
    if n: py("crawler/crawl.py", "--undo", str(n)) and py("build.py")
def schedule():
    if sys.platform != "win32": print("這個選項只適用 Windows。"); return
    c = number("  1. 每週一 09:10 自動檢查\n  2. 每天 09:10 自動檢查\n  3. 取消自動檢查\n請輸入數字：")
    if c in (1, 2):
        cmd = ["schtasks", "/Create", "/F", "/TN", TASK, "/TR", f'"{sys.executable}" "{B / "auto.py"}"', "/ST", "09:10", "/SC"] + (["WEEKLY", "/D", "MON"] if c == 1 else ["DAILY"])
    elif c == 3: cmd = ["schtasks", "/Delete", "/F", "/TN", TASK]
    else: print("請輸入 1 到 3。"); return
    print("設定完成。" if subprocess.run(cmd).returncode == 0 else "設定失敗，請把上面的訊息貼給協助者。")

JOBS = {"1": ("檢查官網，有更新就取代", check), "2": ("指定機構，與官網現況重新對照", full), "3": ("變動已核對完畢", lambda: py("crawler/crawl.py", "--reviewed") and py("build.py")),
        "4": ("還原某次自動更新", undo), "5": ("設定定時自動檢查", schedule), "6": ("只重建網頁（手動改過資料後）", lambda: py("build.py")), "7": ("啟動網頁與問答後台", lambda: py("server/server.py"))}
while True:
    print("\n國際補助機構 AI 規範資料庫")
    for k, (n, _) in JOBS.items(): print(f"  {k}. {n}")
    print("  0. 離開")
    c = input("請輸入數字：").strip()
    if c == "0": break
    if c not in JOBS: print("請輸入 0 到 7。"); continue
    try: JOBS[c][1]()
    except KeyboardInterrupt: print("\n已停止。")
