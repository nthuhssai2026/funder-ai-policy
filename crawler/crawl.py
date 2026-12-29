#!/usr/bin/env python3
"""定時檢查官方網址；規範有更新時，以新內容取代 data/policies.json 的舊內容。

流程：抓取 → 與上次文字比對 → 有變動才請模型對照 → 程式檢查引文與分類 → 取代並保留舊值。
沒有設定 API_KEY 時只偵測、不取代，等設定後下次執行會補做。

用法：crawl.py              檢查全部網址
      crawl.py --full 5     不論有無變動，拿編號 5 的官方現況重新對照（省略編號為全部）
      crawl.py --reviewed   把所有變動標示為已核對
      crawl.py --undo 3     還原第 3 次更新（編號見 data/history.json）
"""
import difflib, hashlib, io, json, os, re, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urldefrag, urljoin
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B))
from build import validate  # noqa: E402

TW = timezone(timedelta(hours=8))
AI = re.compile(r"(?<![A-Za-z])A\.?I(?![A-Za-z])|artificial intelligence|generative|人工智[能慧]|生成式|生成AI|인공지능|생성형", re.I)
UA = {"User-Agent": "Mozilla/5.0 (compatible; NTHU-HSSAI-policy-watch/2.0)", "Accept-Language": "en,zh-TW;q=0.8,ja;q=0.6,ko;q=0.5"}
MIN_CHARS, MAX_DOC, MAX_VALUE = 300, 60000, 700
FIELDS = {"text.applicant", "text.execution", "text.selection", "text.reviewer", "text.consequence", "declare_who", "view_who", "scope",
          "codes.reviewer", "codes.disclosure", "codes.scoring", "codes.consequence"}

def load_env():
    f = B / "server/.env"
    if f.exists():
        for l in f.read_text(encoding="utf-8").splitlines():
            if l.strip() and not l.strip().startswith("#") and "=" in l:
                k, v = l.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip("\"'"))

def now(): return datetime.now(TW)
def sha(t): return hashlib.sha256(t.encode()).hexdigest()
def norm(t): return "\n".join(l for l in (re.sub(r"\s+", " ", x).strip() for x in t.splitlines()) if l)
def read_json(p, default): return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
def save(p, t):
    with open(p, "w", encoding="utf-8", newline="\n") as f: f.write(t)
def write_json(p, o):
    """先寫暫存檔再換上，中途中斷也不會弄壞資料。"""
    t = p.with_suffix(".tmp"); save(t, json.dumps(o, ensure_ascii=False, indent=1)); os.replace(t, p)

# ---------- 抓取 ----------
def fetch(url):
    for i in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=60); r.raise_for_status(); return r
        except requests.RequestException as e:
            last = e; time.sleep(2)
    raise last

def extract(body, ctype, url, match=None):
    """回傳 (文字, 值得注意的連結 {網址: 文字})"""
    if body[:5] == b"%PDF-" or "pdf" in ctype.lower():
        return norm("\n".join(pg.extract_text() or "" for pg in PdfReader(io.BytesIO(body)).pages)), {}
    s, pat, links = BeautifulSoup(body, "html.parser"), re.compile(match) if match else AI, {}
    for a in s.find_all("a", href=True):
        t = " ".join(a.get_text(" ").split()); u = urldefrag(urljoin(url, a["href"]))[0]
        if t and u.startswith("http") and pat.search(t): links[u] = t[:120]
    for x in s(["script", "style", "nav", "footer", "header", "noscript", "form"]): x.decompose()
    main = s.find("main") or s.find("article") or s.body or s
    return norm(main.get_text("\n")), links

# ---------- 對照與檢查 ----------
def excerpt(text):
    """長文件只取提到 AI 的段落及前後文。"""
    if len(text) <= MAX_DOC: return text
    L = text.splitlines(); keep = set()
    for i, l in enumerate(L):
        if AI.search(l): keep.update(range(max(0, i - 12), min(len(L), i + 13)))
    head = "\n".join(L[:15]); out, prev = [head, "……"], None
    for i in sorted(keep):
        if prev is not None and i != prev + 1: out.append("……")
        out.append(L[i]); prev = i
    return "\n".join(out)[:MAX_DOC]

def ask_model(p, levels, label, text, diff):
    """回傳模型輸出的 dict；連線或格式錯誤會丟出例外，下次執行會重試。"""
    cur = {k: p[k] for k in ("name", "text", "codes", "declare_who", "view_who", "scope")}
    msg = (f"【現有資料】\n{json.dumps(cur, ensure_ascii=False)}\n\n【可用分類】\n{json.dumps(levels, ensure_ascii=False)}\n\n【文件名稱】{label}\n\n"
           + (f"【與上次抓取的差異（- 舊，+ 新）】\n{chr(10).join(diff)[:8000]}\n\n" if diff else "") + f"【官方最新文字】\n{excerpt(text)}")
    r = requests.post(os.environ.get("API_URL", "https://api.anthropic.com/v1/messages"), timeout=180,
        headers={"x-api-key": os.environ["API_KEY"], "anthropic-version": "2023-06-01"},
        json={"model": os.environ.get("MODEL", "claude-sonnet-5-6"), "max_tokens": 8000,
              "system": (B / "prompt/update.md").read_text(encoding="utf-8"), "messages": [{"role": "user", "content": msg}]})
    if not r.ok: raise RuntimeError(f"模型服務回傳 {r.status_code}")
    t = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    o = json.loads(t[t.index("{"):t.rindex("}") + 1])
    if not isinstance(o.get("substantive"), bool) or not isinstance(o.get("updates"), list): raise ValueError("模型輸出格式不符")
    return o

squash = lambda s: re.sub(r"\s+", "", s).translate(str.maketrans("“”‘’–—", "\"\"''--")).lower()
get = lambda p, f: p[f.split(".")[0]][f.split(".")[1]] if "." in f else p[f]
def put(p, f, v):
    if "." in f: a, b = f.split("."); p[a][b] = v
    else: p[f] = v

def check(p, levels, text, updates):
    """逐項檢查；任一項不合格就整批不採用。回傳 (可用的改動, 問題)。"""
    ok, bad, body, seen = [], [], squash(text), set()
    for u in updates:
        f, v, q = (str(u.get(k, "")).strip() for k in ("field", "value", "quote")) if isinstance(u, dict) else ("", "", "")
        cjk = len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", q)) * 2 > len(squash(q))
        if f not in FIELDS or f in seen: bad.append(f"欄位「{f}」不可更改或重複"); continue
        seen.add(f)
        if not v or len(v) > MAX_VALUE: bad.append(f"{f} 的新內容空白或過長")
        elif f.startswith("codes.") and v not in levels[f[6:]]: bad.append(f"{f} 的「{v}」不在分類清單")
        elif len(squash(q)) < (8 if cjk else 16) or squash(q) not in body: bad.append(f"{f} 的引文在官方文字中找不到")
        elif v != get(p, f): ok.append({"field": f, "old": get(p, f), "new": v, "quote": q[:300]})
    return ok, bad

# ---------- 主流程 ----------
def run(root=B, getter=fetch, model=ask_model, full=None):
    """full：None 為一般檢查；空集合為全部重新對照；{編號} 為指定機構。"""
    pf, sf, hf = root / "data/policies.json", root / "data/watch_status.json", root / "data/history.json"
    snap, rep = root / "snapshots", root / "reports"
    snap.mkdir(exist_ok=True); rep.mkdir(exist_ok=True)
    db, status, hist = read_json(pf, None), read_json(sf, {}), read_json(hf, [])
    today, has_key = now().strftime("%Y-%m-%d"), bool(os.environ.get("API_KEY")) or model is not ask_model
    if full is not None and not has_key: print("重新對照需要 API_KEY，請先在 server/.env 設定。"); return None
    N = dict(updated=[], same=[], pending=[], failed=[], links=[], first=0, checked=0)
    live = set()
    for p in db["policies"]:
        if full and p["id"] not in full: live.update(s["url"] for s in p["sources"] + p.get("watch", [])); continue
        for s, watch in [(s, False) for s in p["sources"]] + [(s, True) for s in p.get("watch", [])]:
            key = s["url"]; url = urldefrag(key)[0]; live.add(key); N["checked"] += 1
            old = status.get(key, {}); sid = sha(url)[:16]; tf, lf = snap / f"{sid}.txt", snap / f"{sid}.links.json"
            who = f"{p['short']}／{s['label']}"
            try:
                r = getter(url); text, links = extract(r.content, r.headers.get("Content-Type", ""), url, s.get("match"))
                if len(text) < MIN_CHARS: raise ValueError(f"只取得 {len(text)} 字，可能是網頁殼或需要 JavaScript")
            except Exception as e:   # 讀不到時保留舊資料，不當成更新
                N["failed"].append((who, key, str(e)[:200])); status[key] = {**old, "checked": today, "status": "無法讀取，請人工查看"}; continue
            known = read_json(lf, None)
            if known is not None: N["links"] += [(who, t, u) for u, t in links.items() if u not in known]
            write_json(lf, {**(known or {}), **links})
            h = sha(text); rec = {**old, "checked": today, "error": ""}
            if watch: status[key] = {**rec, "hash": h, "status": "入口頁，追蹤新連結"}; continue
            base = old.get("hash")
            if full is None and (not base or base == h):
                N["first"] += not base
                rec.update(hash=h, status=rec.get("note") or ("無變動" if base else "已建立基準")); rec.pop("held", None)
                save(tf, text); status[key] = rec; continue
            diff = [l for l in difflib.unified_diff(tf.read_text(encoding="utf-8").splitlines(), text.splitlines(), lineterm="", n=0)
                    if l[:1] in "+-" and l[:3] not in ("+++", "---")] if tf.exists() else []
            if full is None and not has_key:
                N["pending"].append((who, key, "尚未設定 API_KEY，資料未取代", diff)); status[key] = {**rec, "changed": today, "status": "官網有變動，資料尚未更新"}; continue
            if full is None and old.get("held") == h:   # 同一版已判定需人工處理，不重複花費
                N["pending"].append((who, key, "先前自動更新未通過檢查，等待人工處理", diff)); status[key] = rec; continue
            try: o = model(p, db["levels"], s["label"], text, diff)
            except Exception as e:   # 不前進基準，下次重試
                N["pending"].append((who, key, f"對照失敗，下次重試：{str(e)[:120]}", diff)); status[key] = {**rec, "changed": today, "status": "官網有變動，資料尚未更新"}; continue
            ok, bad = check(p, db["levels"], text, o["updates"]) if o["substantive"] else ([], [])
            if bad:
                N["pending"].append((who, key, "自動更新未通過檢查：" + "；".join(bad), diff)); status[key] = {**rec, "held": h, "changed": today, "status": "官網有變動，需人工更新"}; continue
            reason = str(o.get("reason", ""))[:300]
            if ok:
                trial = json.loads(json.dumps(db)); t = next(x for x in trial["policies"] if x["id"] == p["id"])
                for c in ok: put(t, c["field"], c["new"])
                e = {"no": max([x["no"] for x in hist], default=0) + 1, "date": now().strftime("%Y-%m-%d %H:%M"), "id": p["id"], "short": p["short"],
                     "source": s["label"], "url": key, "reason": reason, "changes": ok, "reviewed": False, "undone": False}
                errs = validate(trial)
                if errs:
                    N["pending"].append((who, key, "更新後資料不合格：" + "；".join(errs), diff)); status[key] = {**rec, "held": h, "changed": today, "status": "官網有變動，需人工更新"}; continue
                hist.append(e); write_json(hf, hist)
                for c in ok: put(p, c["field"], c["new"])
                trial = None; write_json(pf, db)
                N["updated"].append((who, key, e)); rec["note"] = f"{today} 已自動更新，待核對"
            else: N["same"].append((who, key, reason or "內容相同"))
            rec.update(hash=h, changed=today if ok else rec.get("changed", ""), status=rec.get("note") or "無規範變動"); rec.pop("held", None)
            save(tf, text); status[key] = rec
    write_json(sf, {u: v for u, v in status.items() if u in live})
    report(rep, today, N)
    return N

def report(rep, today, N):
    L = [f"# 規範追蹤報告 {today}", "", f"檢查 {N['checked']} 個網址：已更新 {len(N['updated'])}、待處理 {len(N['pending'])}、有變動但不影響規範 {len(N['same'])}、"
         f"無法讀取 {len(N['failed'])}、新連結 {len(N['links'])}、新建基準 {N['first']}。", ""]
    if N["updated"]:
        L += ["## 已自動取代，請核對", ""]
        for who, u, e in N["updated"]:
            L += [f"### 第 {e['no']} 次更新：{who}", u, "", e["reason"], ""]
            for c in e["changes"]: L += [f"- **{c['field']}**", f"  - 舊：{c['old']}", f"  - 新：{c['new']}", f"  - 原文依據：{c['quote']}"]
            L += ["", f"要還原：`python crawler/crawl.py --undo {e['no']}`", ""]
    if N["pending"]:
        L += ["## 有變動但尚未取代", ""]
        for who, u, why, diff in N["pending"]:
            L += [f"### {who}", u, "", why, ""]
            ai = [x for x in diff if AI.search(x)] or diff
            if ai: L += ["```diff", *[x[:300].replace("```", "'''") for x in ai[:30]], "```", ""]
    if N["links"]: L += ["## 新出現的連結（可能是新版文件）", "", "若是新版，請把 `data/policies.json` 該筆的來源網址換成新網址，再執行 `--full 編號`。", ""] + [f"- {n}：{t} {u}" for n, t, u in N["links"]] + [""]
    if N["same"]: L += ["## 有變動但不影響規範", ""] + [f"- {n}：{w}" for n, _, w in N["same"]] + [""]
    if N["failed"]: L += ["## 無法讀取", ""] + [f"- {n}：{u}（{e}）" for n, u, e in N["failed"]] + [""]
    out = rep / f"{today}.md"
    if out.exists(): out = rep / f"{today}-{now().strftime('%H%M%S')}.md"
    save(out, "\n".join(L)); print(L[2]); print(f"報告：{out}")

def mark_reviewed(root=B):
    sf, hf = root / "data/watch_status.json", root / "data/history.json"
    st, hist = read_json(sf, {}), read_json(hf, [])
    n = sum(not e["reviewed"] for e in hist)
    for e in hist: e["reviewed"] = True
    for v in st.values():
        v.pop("note", None)
        if v.get("held"): v["hash"] = v.pop("held"); n += 1
        if v["status"].endswith(("待核對", "需人工更新")): v["status"] = f"{v.get('changed', '')} 變動，已核對"
    if hist: write_json(hf, hist)
    if st: write_json(sf, st)
    print(f"已標示 {n} 項為核對完成。"); return n

def undo(no, root=B):
    pf, hf = root / "data/policies.json", root / "data/history.json"
    db, hist = read_json(pf, None), read_json(hf, [])
    e = next((x for x in hist if x["no"] == no), None)
    if not e or e["undone"]: print("找不到這次更新，或已經還原。"); return False
    p = next(x for x in db["policies"] if x["id"] == e["id"])
    if any(get(p, c["field"]) != c["new"] for c in e["changes"]): print("這些欄位之後又改過，請先還原較新的更新，或手動修改。"); return False
    for c in e["changes"]: put(p, c["field"], c["old"])
    e["undone"] = e["reviewed"] = True
    sf = root / "data/watch_status.json"; st = read_json(sf, {})
    if e["url"] in st: st[e["url"]].pop("note", None); st[e["url"]]["status"] = "自動更新已還原"; write_json(sf, st)
    write_json(pf, db); write_json(hf, hist); print(f"已還原第 {no} 次更新（{e['short']}）。"); return True

if __name__ == "__main__":
    load_env(); a = sys.argv[1:]
    if "--reviewed" in a: mark_reviewed()
    elif "--undo" in a: sys.exit(0 if undo(int(a[a.index("--undo") + 1])) else 1)
    elif "--full" in a: sys.exit(1 if run(full={int(x) for x in a[a.index("--full") + 1:]}) is None else 0)
    else: run()
