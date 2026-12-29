#!/usr/bin/env python3
"""把 data/policies.json、prompt/ask.md、追蹤狀態合成單一 index.html。"""
import json, os, re, sys
from pathlib import Path
B = Path(__file__).resolve().parent
js = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")

def validate(db):
    errs, ids = [], set()
    for p in db["policies"]:
        if p["id"] in ids: errs.append(f"編號重複：{p['id']}")
        ids.add(p["id"])
        for k, v in p["codes"].items():
            if v not in db["levels"][k]: errs.append(f"#{p['id']} {k} 的分類「{v}」不在 levels 清單")
        for k in ("applicant", "execution", "selection", "reviewer", "consequence"):
            if not p["text"].get(k): errs.append(f"#{p['id']} 缺少 text.{k}（沒有資料請寫「未載明」）")
        if not p["sources"]: errs.append(f"#{p['id']} 沒有官方來源")
        for s in p["sources"]:
            if not s["url"].startswith("https://"): errs.append(f"#{p['id']} 網址須為 https：{s['url']}")
        for s in p.get("watch", []):
            if not s["url"].startswith("https://"): errs.append(f"#{p['id']} 網址須為 https：{s['url']}")
    return errs

def main():
    db = json.loads((B / "data/policies.json").read_text(encoding="utf-8"))
    errs = validate(db)
    if errs:
        print("資料有誤，未產生網頁：\n" + "\n".join(errs)); return 1
    f = B / "data/watch_status.json"
    watch = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    hf = B / "data/history.json"
    hist = [e for e in json.loads(hf.read_text(encoding="utf-8")) if not e["undone"]] if hf.exists() else []
    api = os.environ.get("ASK_API", "")
    h = (B / "template.html").read_text(encoding="utf-8")
    for mark, val in (("/*DATA*/", js(db)), ("/*PROMPT*/", js((B / "prompt/ask.md").read_text(encoding="utf-8"))),
                      ("/*WATCH*/", js(watch)), ("/*HIST*/", js(hist)), ('/*API*/""', js(api))):
        assert h.count(mark) == 1, mark
        h = h.replace(mark, val)
    with open(B / "index.html", "w", encoding="utf-8", newline="\n") as f: f.write(h)
    print(f"已產生 index.html（{len(db['policies'])} 個機構）"); return 0

if __name__ == "__main__": sys.exit(main())
