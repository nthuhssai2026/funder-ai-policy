#!/usr/bin/env python3
"""追蹤 data/policies.json 內所有官方網址，偵測文字變動與新出現的 AI 相關連結。

只回報，不改寫 policies.json：規範內容一律由人核對後更新。
輸出：data/watch_status.json（網頁顯示用）、reports/日期.md（變動報告）、
      snapshots/（文字快照，供下次比對；不進 Git）。
"""
import difflib, hashlib, io, json, re, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urldefrag, urljoin
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

B = Path(__file__).resolve().parent.parent
TW = timezone(timedelta(hours=8))
AI = re.compile(r"\bA\.?I\b|artificial intelligence|generative|人工智[能慧]|生成式|生成AI|인공지능|생성형", re.I)
UA = {"User-Agent": "Mozilla/5.0 (compatible; NTHU-HSSAI-policy-watch/1.0)", "Accept-Language": "en,zh-TW;q=0.8,ja;q=0.6,ko;q=0.5"}
MIN_CHARS = 300   # 少於此字數多半是網頁殼，視為未取得本文

def norm(t):
    return "\n".join(l for l in (re.sub(r"\s+", " ", x).strip() for x in t.splitlines()) if l)

def extract(body, ctype, url):
    """回傳 (文字, AI 相關連結 {網址: 文字})"""
    if body[:5] == b"%PDF-" or "pdf" in ctype.lower():
        return norm("\n".join(pg.extract_text() or "" for pg in PdfReader(io.BytesIO(body)).pages)), {}
    s = BeautifulSoup(body, "html.parser")
    links = {}
    for a in s.find_all("a", href=True):
        t = " ".join(a.get_text(" ").split())
        u = urldefrag(urljoin(url, a["href"]))[0]
        if t and u.startswith("http") and AI.search(t): links[u] = t[:120]
    for x in s(["script", "style", "nav", "footer", "header", "noscript", "form"]): x.decompose()
    main = s.find("main") or s.find("article") or s.body or s
    return norm(main.get_text("\n")), links

def fetch(url):
    last = None
    for i in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=40); r.raise_for_status(); return r
        except requests.RequestException as e:
            last = e; time.sleep(2)
    raise last

def run(db, root=B, get=fetch):
    snap, rep = root / "snapshots", root / "reports"
    snap.mkdir(exist_ok=True); rep.mkdir(exist_ok=True)
    sf = root / "data/watch_status.json"
    status = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    today = datetime.now(TW).strftime("%Y-%m-%d")
    changed, failed, new_links, first = [], [], [], 0
    seen = {}
    for p in db["policies"]:
        for s in p["sources"]: seen.setdefault(s["url"], []).append(p["short"])
    for full, who in seen.items():
        url = urldefrag(full)[0]
        name = " / ".join(who)
        old = status.get(full, {})
        sid = hashlib.sha256(url.encode()).hexdigest()[:16]
        tf, lf = snap / f"{sid}.txt", snap / f"{sid}.links.json"
        try:
            r = get(url)
            text, links = extract(r.content, r.headers.get("Content-Type", ""), url)
            if len(text) < MIN_CHARS: raise ValueError(f"只取得 {len(text)} 字，可能是網頁殼或需要 JavaScript")
        except Exception as e:   # 失敗時保留舊快照，不誤判為變動
            failed.append((name, full, str(e)[:200]))
            status[full] = {**old, "checked": today, "status": "無法讀取，請人工查看"}; continue
        h = hashlib.sha256(text.encode()).hexdigest()
        rec = {"checked": today, "hash": h, "changed": old.get("changed", ""), "status": "無變動"}
        if not old.get("hash"): first += 1; rec["status"] = "已建立基準"
        elif old["hash"] != h:
            rec.update(status="內容有變動，待人工核對", changed=today)
            diff = []
            if tf.exists():
                diff = [l for l in difflib.unified_diff(tf.read_text(encoding="utf-8").splitlines(), text.splitlines(), lineterm="", n=0)
                        if l[:1] in "+-" and l[:3] not in ("+++", "---")]
            changed.append((name, full, diff))
        elif old.get("status", "").startswith("內容有變動"): rec["status"] = f"{old.get('changed', '')} 曾變動，待人工核對"
        elif "曾變動" in old.get("status", ""): rec["status"] = old["status"]
        if lf.exists():
            prev = json.loads(lf.read_text(encoding="utf-8"))
            new_links += [(name, t, u) for u, t in links.items() if u not in prev]
        tf.write_text(text, encoding="utf-8"); lf.write_text(json.dumps(links, ensure_ascii=False), encoding="utf-8")
        status[full] = rec
    status = {u: v for u, v in status.items() if u in seen}
    sf.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    L = [f"# 規範追蹤報告 {today}", "", f"共檢查 {len(seen)} 個網址：變動 {len(changed)}、無法讀取 {len(failed)}、新建基準 {first}、新出現的 AI 相關連結 {len(new_links)}。", ""]
    if changed:
        L += ["## 內容有變動，請人工核對", ""]
        for n, u, d in changed:
            ai = [x for x in d if AI.search(x)]
            L += [f"### {n}", u, "", f"變動 {len(d)} 行，其中 {len(ai)} 行提到 AI。" if d else "沒有舊快照可比對，只知雜湊值不同。", ""]
            if d: L += ["```diff", *[x[:300].replace("```", "'''") for x in (ai or d)[:30]], "```", ""]
    if new_links: L += ["## 新出現的 AI 相關連結", ""] + [f"- {n}：{t} {u}" for n, t, u in new_links] + [""]
    if failed: L += ["## 無法讀取", ""] + [f"- {n}：{u}（{e}）" for n, u, e in failed] + [""]
    out = rep / f"{today}.md"
    if out.exists(): out = rep / f"{today}-{datetime.now(TW).strftime('%H%M%S')}.md"   # 同日重跑不覆蓋
    out.write_text("\n".join(L), encoding="utf-8")
    print(L[2]); print(f"報告：{out}")
    return len(changed), len(failed), len(new_links)

def mark_reviewed(root=B):
    """人工核對並更新 policies.json 後執行，清除「待人工核對」標示。"""
    sf = root / "data/watch_status.json"
    if not sf.exists(): print("尚無追蹤紀錄。"); return 0
    st = json.loads(sf.read_text(encoding="utf-8")); n = 0
    for v in st.values():
        if "待人工核對" in v["status"]: v["status"] = f"{v['changed']} 變動，已核對"; n += 1
    sf.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8"); print(f"已標示 {n} 個網址為核對完成。"); return n

if __name__ == "__main__":
    if "--reviewed" in sys.argv: mark_reviewed(); sys.exit()
    run(json.loads((B / "data/policies.json").read_text(encoding="utf-8")))
