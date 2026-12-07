#!/usr/bin/env python3
"""全國董監事 CSV → 查價臺用的公司關聯分片（data/board/co/前2碼.json.gz，共 100 檔、約 65 MB，可用 GitHub 網頁版上傳）。

每家公司：[公司名稱, 董監事清單, 關聯清單, 稅籍資料]
  稅籍資料：[營業地址, 資本額, 設立日期(民國), 組織別, 行業]（來自財政部全國營業(稅籍)登記 BGMOPEN1.csv，選用）
  董監事：[職稱簡碼, 姓名, 所代表法人]
  關聯：[對方統編, 對方名稱, 類型, 說明]
    類型 P＝對方是我的法人董監事（母公司／投資方）
         A＝同一營業地址（同址 2～8 家；超過視為商務中心或集合登記，不採計）
         B＝同一棟建築、不同樓層（同棟 2～5 家）
         H＝總機構與分公司
         C＝我是對方的法人董監事（子公司／被投資方）
         S＝兩家公司有 2 位以上同名董監事
政府機關、銀行、保險、證券、創投等樞紐不算關聯；出現在 20 家以上公司的常見姓名不拿來配對。
集團歸戶在網頁端進行：得標廠商之間有直接關聯，或共同連到同一家公司，就歸為同一集團。
用法：python build_board.py 全國董監事.csv 輸出資料夾 [BGMOPEN1.csv]
"""
import sys, os, re, json, collections, itertools, unicodedata, gzip
import pandas as pd

SRC, OUT = sys.argv[1], sys.argv[2]
TAX = sys.argv[3] if len(sys.argv) > 3 else None
ADDR_MAX = 8
NAME_LIMIT, MIN_SHARED = 20, 2
HUB = re.compile(r'(部|署|局|處|委員會|基金|政府|國庫|管理會|輔導會|中華民國|臺灣省|台灣省|縣|市|公所|大學)$|(銀行|人壽|保險|證券|票券|投資信託|創業投資|創投|基金會|金融控股|農會|漁會|信用合作社)')
BAD = re.compile(r'^\(?(缺額|暫缺|空缺|缺|無|不詳|待補|虛位)\)?$')
TITLE = {"董事長":"董事長","副董事長":"副董事長","常務董事":"常董","董事":"董事","獨立董事":"獨董","監察人":"監察人","執行業務股東":"執行股東","代表公司股東":"代表股東","在中華民國境內負責人/代表人":"在台負責人"}
clean = lambda n: re.sub(r'[（(]無統編[)）]','',str(n)).strip()

df = pd.read_csv(SRC, dtype=str, encoding="utf-8-sig", keep_default_na=False)
df.columns = ["id","name","title","person","rep","shares"]
df["name"] = df["name"].map(clean); df["rep"] = df["rep"].map(clean)
idname = dict(zip(df["id"], df["name"]))
n2 = df.drop_duplicates("id").groupby("name")["id"].apply(list)
name2id = {k:v[0] for k,v in n2.items() if len(v)==1}

links = collections.defaultdict(dict)   # id -> {other: [type, detail]}
for cid, r, pe in zip(df["id"], df["rep"], df["person"]):
    if not r or HUB.search(r): continue
    pid = name2id.get(r)
    if not pid or pid == cid: continue
    links[cid].setdefault(pid, ["P", f"{r} 指派 {pe}"])
    links[pid].setdefault(cid, ["C", f"指派 {pe} 任 {idname[cid]} 董監事"])
p = df[(df["person"].str.len()>=2) & ~df["person"].str.match(BAD)]
pairs = collections.defaultdict(list)
for person, ids in p.groupby("person")["id"].apply(lambda s: sorted(set(s))).items():
    if 2 <= len(ids) <= NAME_LIMIT:
        for a,b in itertools.combinations(ids,2): pairs[(a,b)].append(person)
for (a,b), ps in pairs.items():
    if len(ps) >= MIN_SHARED:
        d = "共同董監事：" + "、".join(sorted(ps)[:5]) + ("…" if len(ps)>5 else "")
        links[a].setdefault(b, ["S", d]); links[b].setdefault(a, ["S", d])

prof = {}; IND = {}; ORG = {}
if TAX:
    t = pd.read_csv(TAX, dtype=str, keep_default_na=False, encoding="utf-8", encoding_errors="replace")
    t = t[t["統一編號"].str.fullmatch(r"\d{8}")]
    CN = {c:i for i,c in enumerate("零一二三四五六七八九", 0)}
    def cn2d(x):
        if x == "十": return "10"
        if "十" in x:
            a, b = x.split("十"); return str((CN.get(a,1) if a else 1)*10 + (CN.get(b,0) if b else 0))
        return "".join(str(CN[c]) for c in x)
    def norm(a):
        a = unicodedata.normalize("NFKC", a).replace("臺", "台")
        a = re.sub(r"\s|\(.*?\)", "", a); a = re.sub(r"[―－─—–]", "-", a)
        a = re.sub(r"\d+鄰", "", a)
        a = re.sub(r"(?<=[區鄉鎮市])[^區鄉鎮市路街段巷弄號\d]{1,4}[里村]", "", a)
        a = re.sub(r"([零一二三四五六七八九十]+)(段|巷|弄)", lambda m: cn2d(m.group(1)) + m.group(2), a)
        a = re.sub(r"(\d+)之(\d+)號", r"\1-\2號", a)
        return a
    t["addr"] = t["營業地址"].map(norm)
    t["bldg"] = t["addr"].str.extract(r"^(.*?\d+(?:-\d+)?號)", expand=False).fillna("")
    for r in t.itertuples(index=False):
        for code, nm in ((r.行業代號, r.名稱), (r.行業代號1, r.名稱1)):
            if code: IND[code] = nm
        prof[r.統一編號] = [r.營業地址, int(r.資本額) if r.資本額.isdigit() else None, r.設立日期, ORG.setdefault(r.組織別名稱, len(ORG)), [c for c in (r.行業代號, r.行業代號1) if c]]
        idname.setdefault(r.統一編號, r.營業人名稱)
    for addr, ids in t.groupby("addr")["統一編號"].apply(lambda s: sorted(set(s))).items():
        if 2 <= len(ids) <= ADDR_MAX and len(addr) > 6:
            for a, b in itertools.combinations(ids, 2):
                links[a].setdefault(b, ["A", ""]); links[b].setdefault(a, ["A", ""])
    for b, ids in t[t["bldg"].str.len() > 6].groupby("bldg")["統一編號"].apply(lambda s: sorted(set(s))).items():
        if 2 <= len(ids) <= 5:
            for a, c in itertools.combinations(ids, 2):
                links[a].setdefault(c, ["B", ""]); links[c].setdefault(a, ["B", ""])
    for cid, hq in zip(t["統一編號"], t["總機構統一編號"]):
        if len(hq)==8 and hq != cid:
            links[cid].setdefault(hq, ["H", "總機構"]); links[hq].setdefault(cid, ["H", "分公司"])
    # 稅籍有、董監事檔沒有的單位（獨資、合夥、分公司等）：只收醫藥相關行業或有關聯者
    med = re.compile(r"藥|醫療")
    board_ids = set(df["id"])
    extra = t[~t["統一編號"].isin(board_ids) & (t["名稱"].str.contains(med) | t["名稱1"].str.contains(med) | (t["總機構統一編號"].str.len()==8) & t["總機構統一編號"].isin(board_ids))]
    print("稅籍補入", len(extra))
else:
    extra = None

os.makedirs(f"{OUT}/co", exist_ok=True)
shard = collections.defaultdict(dict)
for cid, sub in df.groupby("id", sort=False):
    board = [[TITLE.get(t,t), pe, rp] for t,pe,rp in zip(sub["title"], sub["person"], sub["rep"])]
    lk = [[o, idname.get(o,o), t, d] if d else [o, idname.get(o,o), t] for o,(t,d) in links.get(cid,{}).items()][:300]
    shard[cid[:2]][cid] = [idname[cid], board, lk, prof.get(cid)]
if extra is not None:
    for cid in extra["統一編號"]:
        lk = [[o, idname.get(o,o), t_, d] if d else [o, idname.get(o,o), t_] for o,(t_,d) in links.get(cid,{}).items()][:300]
        shard[cid[:2]][cid] = [idname.get(cid,cid), [], lk, prof.get(cid)]
for k, v in shard.items():  # gzip 壓縮，網頁端以 DecompressionStream 解開
    with open(f"{OUT}/co/{k}.json.gz","wb") as f: f.write(gzip.compress(json.dumps(v, ensure_ascii=False, separators=(",",":")).encode("utf-8"), 9, mtime=0))
json.dump({"industry": IND, "org": {v:k for k,v in ORG.items()}}, open(f"{OUT}/codes.json","w",encoding="utf-8"), ensure_ascii=False, separators=(",",":"))
meta = {"source": os.path.basename(SRC), "companies": len(idname), "linked_companies": len(links),
        "links": sum(len(v) for v in links.values())//2, "with_tax_profile": len(prof), "tax_source": os.path.basename(TAX) if TAX else None, "shards": len(shard), "rules": {"name_limit": NAME_LIMIT, "min_shared": MIN_SHARED}}
json.dump(meta, open(f"{OUT}/board_meta.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
print(meta)
