"""Join the asset table by exact folder/filename. Never infer real product IDs."""
import ast
import json
import math
import re
from collections import defaultdict
from hashlib import sha256

from openpyxl import load_workbook
from app.local_materials import PROJECT_ROOT, _archived_tags
from app.archive_overlay import enrich_archived

NAMES = dict(sofa="沙发", carpet="地毯", tea_table="茶几", bed="床", nightstand="床头柜",
             wardrobe="衣柜", lighting="灯具", dinning_table="餐桌", chair="餐椅", desk="书桌",
             book_cabinet="书柜", separate_sofa="单人沙发", sofas_backgroundwall="沙发背景墙",
             entrance_cabinet="玄关柜", tv="电视墙", local_side_table="边几", dinning_board="餐边柜", curtain="窗帘")
TRAIN = {"tv", "dinning_board", "entrance_cabinet", "separate_sofa", "nightstand"}
DEV = {"tea_table", "sofas_backgroundwall"}
TEST = {"bed", "book_cabinet", "carpet", "chair", "desk", "dinning_table", "lighting", "sofa", "wardrobe"}
FIELDS = ("Hue_category_dominant", "Mat_category_dominant", "Visual_Mass", "Line_Style",
          "Corner_Type", "Form_Support", "Surface_Pattern", "Mat_Tactility")
ZH = dict(White_Cream="奶油白", Beige_Taupe="米色灰褐色", Grey="灰色", Brown="棕色", Multi="多色",
          White="白色", Black="黑色", Neutral="中性色", Green="绿色", Blue="蓝色", Transparent="透明",
          Yellow_Orange="橙黄色", Pink_Purple="粉紫色", Wood="木质", Fabric="布艺", Stone="石材",
          Plastic="塑料", Metal="金属", Leather="皮革", Rattan="藤编", Glass="玻璃", Ceramic="陶瓷",
          Standard="中等体量", Chubby_Block="厚重饱满", Airy_Slim="轻盈纤细", Rectilinear="直线",
          Curvilinear="曲线", Biomorphic="有机轮廓", Rounded="圆润", Soft_Wrapped="软包", Sharp="棱角分明",
          Grounded="落地", Leggy="细腿", Pedestal="底座", Cantilever="悬挑", Solid="纯色",
          Texture_Only="素纹", Organic="自然纹理", Geometric="几何纹", Smooth_Sleek="光滑",
          Soft_Plush="柔软绒面", Rough_Raw="粗糙质朴")


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def worksheet(path):
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        records = defaultdict(list)
        rows = book.active.values
        headers = next(rows)
        for i, values in enumerate(rows, 2):
            r = dict(zip(headers, values))
            stem = r.get("level3_folder")
            if not stem or r.get("json_filename") != f"{stem}.json":
                continue
            raw = r.get("styleList") or "[]"
            try:
                styles = ast.literal_eval(raw)
                if not isinstance(styles, list) or not all(isinstance(s, str) for s in styles):
                    continue
                size = tuple(float(r["size." + k] or 0) for k in ("length", "width", "height"))
            except (ValueError, TypeError, SyntaxError):
                continue
            records[stem].append((i, tuple(sorted(set(styles))), size))
        return records
    finally:
        book.close()


def resolve(rows, asset):
    # Reject ambiguity per field. Repeated identical rows are safe to consolidate.
    styles = {s for _, s, _ in rows}
    sizes = {s for _, _, s in rows}
    size = next(iter(sizes)) if len(sizes) == 1 else ()
    hints = [asset["styleList"]] if asset["styleList"] else []
    evidence = {}
    caption = asset["Dense_Caption"]
    match = re.search(r"\b(oak|ash wood|birch|natural wood|solid wood|light wood|beech|elm)\b", caption, re.I)
    if (match and asset["category"] not in {"carpet", "lighting"}
            and asset["Mat_category_dominant"] == "Wood"
            and asset["Hue_category_dominant"] in {"Brown", "Beige_Taupe"}):
        hints.append("原木风")
        evidence["原木风"] = caption[max(0, match.start()-30):match.end()+38]
    confirmed = list(next(iter(styles))) if len(styles) == 1 else []
    return dict(styles=confirmed, suggestions=[s for s in hints if s not in confirmed],
                rows=[i for i, _, _ in rows], evidence=evidence,
                conflict=len(styles) > 1 or len(sizes) > 1,
                size=dict(zip(("length", "width", "height"), size))
                if size and all(math.isfinite(n) and n > 0 for n in size) else {})


def prepare(root, out, install=False):
    archive, table = [next(root.rglob(n)) for n in ("资产标签json.zip", "资产标注结果表.xlsx")]
    lookup = worksheet(table)
    assets = list(_archived_tags(archive, set(NAMES)))
    if not assets or len(set(x["modelName"] for x in assets)) != len(assets):
        raise ValueError("Missing or duplicate archive names")
    records = {a["modelName"]: resolve(lookup[a["modelName"]], a) for a in assets}
    if not any(r["rows"] for r in records.values()):
        raise ValueError("No exact folder/filename matches")
    meta = dict(schema=1, archive_sha256=sha256(archive.read_bytes()).hexdigest(),
                table_sha256=sha256(table.read_bytes()).hexdigest(), records=records)
    save(out/"archive-metadata.json", meta)
    result = []
    for a in assets:
        r = records[a["modelName"]]
        row = enrich_archived(a, r)
        row["original_style"] = a["styleList"]
        row["styleList"] = r["styles"] + r["suggestions"]
        result.append({k: row[k] for k in ("modelID", "modelName", "category", "original_style",
                       "styleList", "verified_styles", "style_suggestions", *FIELDS)})
    save(out/"catalog.json", result)
    if install:
        save(PROJECT_ROOT/"data/local-demo/archive-metadata.json", meta)
    print("assets, matched, styles, sizes, conflicts", len(assets), *[
        sum(bool(r[k]) for r in records.values()) for k in ("rows", "styles", "size", "conflict")])
    return result


def describe(a):
    return " ".join([NAMES[a["category"]], *a["styleList"], *[ZH.get(a[k], a[k]) for k in FIELDS]])
