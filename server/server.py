#!/usr/bin/env python3
"""問答後台。沿用「AI 課程建議後台」的做法：金鑰只在 .env，通行碼加每日上限，僅用標準函式庫。"""
import hmac, json, os, sys, threading, time, urllib.error, urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
B = Path(__file__).resolve().parent; ROOT = B.parent; LOG = B / "usage.log"
if (B / ".env").exists():
    for l in (B / ".env").read_text(encoding="utf-8").splitlines():
        if l.strip() and not l.strip().startswith("#") and "=" in l:
            k, v = l.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
E = os.environ.get
KEY, MODEL, PASS = E("API_KEY", ""), E("MODEL", "claude-sonnet-5-6"), E("PASSCODE", "")
LIMIT, PORT, URL = int(E("DAILY_LIMIT", "40")), int(E("PORT", "8788")), E("API_URL", "https://api.anthropic.com/v1/messages")
ORIGIN = E("ALLOW_ORIGIN", "https://nthuhssai2026.github.io")
lock = threading.Lock()

def used():
    t = date.today().isoformat()
    return sum(l.startswith(t) for l in LOG.read_text(encoding="utf-8").splitlines()) if LOG.exists() else 0

def reserve():
    """先記一次再呼叫模型，避免同時送出時超過上限。"""
    with lock:
        if used() >= LIMIT: return False
        with LOG.open("a", encoding="utf-8") as f: f.write(f"{date.today()} {time.strftime('%H:%M:%S')} ask\n")
        return True

def context(ids):
    db = json.loads((ROOT / "data/policies.json").read_text(encoding="utf-8"))
    keep = ("id", "name", "region", "status", "text", "declare_who", "view_who", "codes", "scope", "flag")
    hf = ROOT / "data/history.json"
    fresh = {e["id"] for e in json.loads(hf.read_text(encoding="utf-8")) if not e["reviewed"]} if hf.exists() else set()
    return [{**{k: p[k] for k in keep}, "自動更新待核": p["id"] in fresh} for p in db["policies"] if p["id"] in ids]

def ask(question, ids, view, history):
    data = context(ids)
    if not data: raise ValueError("篩選範圍內沒有資料")
    system = (ROOT / "prompt/ask.md").read_text(encoding="utf-8")
    msgs = []
    for h in history[-2:]:
        if h.get("q") and h.get("a"): msgs += [{"role": "user", "content": str(h["q"])[:1000]}, {"role": "assistant", "content": str(h["a"])[:4000]}]
    msgs.append({"role": "user", "content": f"使用者視角：{view}\n\n【資料】\n{json.dumps(data, ensure_ascii=False)}\n\n【問題】\n{question}"})
    req = urllib.request.Request(URL, json.dumps({"model": MODEL, "max_tokens": 2000, "system": system, "messages": msgs}).encode(),
        {"content-type": "application/json", "x-api-key": KEY, "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=120) as r: out = json.load(r)
    return "".join(b.get("text", "") for b in out["content"] if b.get("type") == "text")

class H(BaseHTTPRequestHandler):
    def out(self, code, body, ctype="application/json; charset=utf-8"):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(b))), ("Access-Control-Allow-Origin", ORIGIN), ("Access-Control-Allow-Headers", "content-type")): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
    def do_OPTIONS(self): self.out(204, b"")
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"): return self.out(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/status": return self.out(200, {"service": "funder-ai-policy", "api_key_set": bool(KEY), "passcode_required": bool(PASS), "used_today": used(), "daily_limit": LIMIT})
        self.out(404, {"error": "找不到頁面"})
    def do_POST(self):
        if self.path != "/api/ask": return self.out(404, {"error": "找不到頁面"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 60000: return self.out(413, {"error": "內容過長"})
            q = json.loads(self.rfile.read(n)); text = str(q["question"]).strip()[:1000]
            ids = {int(i) for i in q["ids"]}; view = str(q.get("view", ""))[:20]; hist = q.get("history") or []
            assert text and all(isinstance(h, dict) for h in hist)
        except Exception: return self.out(400, {"error": "請求格式錯誤"})
        if PASS and not hmac.compare_digest(str(q.get("passcode", "")).encode(), PASS.encode()): return self.out(403, {"error": "通行碼錯誤"})
        if not KEY: return self.out(500, {"error": "後台尚未設定 API_KEY"})
        if not reserve(): return self.out(429, {"error": f"今日已達 {LIMIT} 次上限"})
        try: self.out(200, {"text": ask(text, ids, view, hist)})
        except ValueError as e: self.out(400, {"error": str(e)})
        except urllib.error.HTTPError as e: print("模型 API", e.code, e.read()[:300], file=sys.stderr); self.out(502, {"error": f"模型服務回傳 {e.code}"})
        except Exception as e: print(repr(e), file=sys.stderr); self.out(502, {"error": "呼叫模型失敗"})

if __name__ == "__main__":
    print(f"問答後台 http://localhost:{PORT}　金鑰：{'已設定' if KEY else '未設定'}　通行碼：{'開啟' if PASS else '關閉'}")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
