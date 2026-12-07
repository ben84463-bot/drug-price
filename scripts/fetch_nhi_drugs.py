#!/usr/bin/env python3
"""下載「健保用藥品項查詢項目檔」(data.gov.tw 資料集 23715)，轉成查價台用的 JSON。

輸出：
  data/nhi_drugs.json  {"fields":[...], "rows":[[...], ...]}
  data/nhi_meta.json   更新時間、來源網址、筆數
只用 Python 標準庫，可在 GitHub Actions 直接執行。
"""
import csv, io, json, os, sys, urllib.request, zipfile, datetime, hashlib

DATASET_ID = "23715"
RESOURCE_ID = "A21030000I-E41001-001"
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")

# 依序嘗試的下載來源：先問 data.gov.tw 目前的下載網址，再試健保署直連
META_API = f"https://data.gov.tw/api/v2/rest/dataset/{DATASET_ID}"
FALLBACK_URLS = [
    f"https://info.nhi.gov.tw/api/iode0000s01/Dataset?rId={RESOURCE_ID}",
    f"https://data.nhi.gov.tw/resource/mask/{RESOURCE_ID}.csv",
]

# 輸出欄位：(輸出鍵, 可能的原始欄名)
FIELDS = [
    ("code",  ["藥品代號", "藥品代碼"]),
    ("en",    ["藥品英文名稱", "英文名稱"]),
    ("zh",    ["藥品中文名稱", "中文名稱"]),
    ("spec",  ["規格量", "藥品規格量"]),
    ("unit",  ["規格單位", "藥品規格單位"]),
    ("price", ["支付價", "參考價", "藥價參考金額"]),
    ("start", ["有效起日", "藥價參考日期"]),
    ("end",   ["有效迄日", "藥價參考截止日期"]),
    ("maker", ["藥商", "製造廠名稱", "藥商名稱"]),
    ("form",  ["劑型", "藥品劑型"]),
    ("ing",   ["成份", "成分", "成份名稱"]),
    ("atc",   ["ATC代碼", "ATC_CODE", "ATC CODE", "ATC碼"]),
    ("mix",   ["單複方", "單/複方註記"]),
]

UA = {"User-Agent": "Mozilla/5.0 (drug-price-board; +https://ben84463-bot.github.io)"}


def get(url, timeout=120):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def candidate_urls():
    urls = []
    try:
        body, _ = get(META_API, 60)
        meta = json.loads(body.decode("utf-8"))
        dist = (meta.get("result") or meta).get("distribution") or []
        # CSV 優先
        dist.sort(key=lambda d: 0 if "CSV" in str(d.get("resourceFormat", "")).upper() else 1)
        for d in dist:
            u = d.get("resourceDownloadUrl") or d.get("downloadURL")
            if u:
                urls.append(u)
        print(f"data.gov.tw 回報 {len(urls)} 個下載網址", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"讀取 data.gov.tw 詮釋資料失敗：{e}", file=sys.stderr)
    return urls + FALLBACK_URLS


def decode(raw):
    if raw[:2] == b"PK":  # ZIP：取裡面最大的 csv/txt
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))] or z.namelist()
        raw = z.read(max(names, key=lambda n: z.getinfo(n).file_size))
    for enc in ("utf-8-sig", "cp950", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse(text):
    sample = text[:5000]
    delim = max([",", "\t", ";", "|"], key=sample.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    header = [h.strip().strip('"') for h in rows[0]]
    idx = {}
    for key, names in FIELDS:
        idx[key] = next((i for i, h in enumerate(header) if any(n in h for n in names)), -1)
    if idx["code"] < 0 or idx["price"] < 0:
        raise ValueError(f"找不到必要欄位（藥品代號／參考價），表頭：{header[:20]}")
    out = []
    for r in rows[1:]:
        if len(r) < 3:
            continue
        rec = []
        for key, _ in FIELDS:
            i = idx[key]
            v = r[i].strip() if 0 <= i < len(r) else ""
            if key == "price":
                try:
                    v = float(v.replace(",", "")) if v else None
                except ValueError:
                    v = None
            rec.append(v)
        if rec[0]:
            out.append(rec)
    return [k for k, _ in FIELDS], out, header


def main():
    last_err = None
    for url in candidate_urls():
        try:
            print(f"嘗試下載：{url}", file=sys.stderr)
            raw, ctype = get(url)
            if len(raw) < 10000:
                raise ValueError(f"檔案太小（{len(raw)} bytes，{ctype}），可能不是資料檔")
            fields, rows, header = parse(decode(raw))
            if len(rows) < 1000:
                raise ValueError(f"只解析出 {len(rows)} 筆，判定為失敗")
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"  失敗：{e}", file=sys.stderr)
    else:
        print(f"所有來源都失敗，保留舊資料。最後錯誤：{last_err}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(OUT_DIR, exist_ok=True)
    data = json.dumps({"fields": fields, "rows": rows}, ensure_ascii=False, separators=(",", ":"))
    path = os.path.join(OUT_DIR, "nhi_drugs.json")
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    digest = hashlib.sha256(data.encode()).hexdigest()[:12]
    if old == data:
        print("資料沒有變動。", file=sys.stderr)
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(data)
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    meta = {"updated": now.strftime("%Y-%m-%d"), "source": url, "dataset": f"https://data.gov.tw/dataset/{DATASET_ID}",
            "rows": len(rows), "codes": len({r[0] for r in rows}), "sha": digest, "header": header}
    with open(os.path.join(OUT_DIR, "nhi_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"完成：{len(rows)} 筆、{meta['codes']} 個藥品代號。", file=sys.stderr)


if __name__ == "__main__":
    main()
