"""Read optional portfolio input archives without extracting or uploading them."""
from __future__ import annotations

import ast
import json
import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

from app.archive_overlay import enrich_archived, read_enrichment

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Loading the tools package would initialize database and vector clients in offline training.
ALIAS_TO_CANONICAL = run_path(str(PROJECT_ROOT / 'app/chat/agent/tools/cat_mapping.py'))['ALIAS_TO_CANONICAL']

BATH_VANITY = "卫浴/浴室柜"
PRODUCT_NAMES = {
    BATH_VANITY: "浴室柜", "卫浴/淋浴房": "淋浴房", "卫浴/浴缸": "浴缸",
    "卫浴/淋浴房地垫": "淋浴房地垫", "卫浴/马桶套组": "马桶套组", "卫浴/马桶": "马桶",
    "组合/卫浴组合": "卫浴组合", "灯具/铝扣板灯光": "铝扣板灯光",
    "硬装/天花": "天花", "硬装/吊顶材质": "吊顶材质",
}
_MAIN_IMAGE_NAMES = {"bathroom_ceiling_000001": "ceiling_000001_topview.png", "铝扣板": "diffuse.jpeg"}
_COLOR = {
    "Beige": "Beige_Taupe", "Taupe": "Beige_Taupe", "Cream": "White_Cream",
    "Gray": "Grey", "Pink": "Pink_Purple", "Red": "Red_Burgundy",
    "Orange": "Yellow_Orange", "Yellow": "Yellow_Orange", "Purple": "Pink_Purple",
}
_STYLE_WORDS = (
    (r"\bcream style\b", "奶油风"),
    (r"\bscandinavian\b|\bnordic\b", "北欧风"),
    (r"\bwabi.sabi\b", "侘寂风"),
    (r"\bmodern minimalis", "现代简约风"),
)


@lru_cache(maxsize=1)
def materials_root() -> Path | None:
    from app.config import settings

    names = ("知识底座前置任务材料", "知识底座前置任务材料同步")
    candidates = (
        [Path(settings.LOCAL_DEMO_MATERIALS)] if settings.LOCAL_DEMO_MATERIALS
        else [parent / name for parent in PROJECT_ROOT.parents for name in names]
    )
    return next((path.resolve() for path in candidates if path.is_dir()), None)


@lru_cache(maxsize=1)
def archived_layout() -> dict | None:
    root = materials_root()
    archive = next(root.rglob("*户型数据*.zip"), None) if root else None
    if not archive:
        return None
    with ZipFile(archive) as data:
        entry = next((name for name in data.namelist()
                      if name.endswith("/001469/structural_info_0.json")), None)
        return json.loads(data.read(entry)) if entry else None


def _path(model_id: str) -> str:
    # Logical IDs for the local scene only. These are not downloaded 3D files.
    return f"/Z/003Prod_Model_test_vrscene/LOCAL_ARCHIVE/asset_{model_id}/asset_{model_id}.vrscene"


def _archived_tags(archive: Path, categories: set[str]):
    aliases = {name.casefold(): value for name, value in ALIAS_TO_CANONICAL.items()}
    with ZipFile(archive) as data:
        for entry in data.namelist():
            if not entry.startswith("json_data/") or not entry.endswith(".json"):
                continue
            stem = Path(entry).stem
            category = aliases.get(stem.rsplit("_", 1)[0].casefold())
            if category not in categories:
                continue
            raw = json.loads(data.read(entry))
            if not isinstance(raw, dict):
                continue
            shape = raw.get("Form_Silhouette") or {}
            material = raw.get("Material_Tactility") or {}
            color = raw.get("Color_Pattern") or {}
            caption = str(raw.get("Dense_Caption", ""))
            style = next((s for pattern, s in _STYLE_WORDS if re.search(pattern, caption, re.I)), "")
            model_id = str(10**17 + int(sha256(stem.encode()).hexdigest()[:12], 16))
            rgb = re.search(r"RGB\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", str(color.get("Color_Value")))
            hue = str(color.get("Hue", ""))
            family = material.get("Mat_Family") or []
            yield {
                "modelID": model_id, "modelName": stem, "filePath": _path(model_id),
                "category": category, "styleList": style, "archive_source": "label_json",
                "style_inferred": bool(style), "Dense_Caption": caption,
                "Hue_category_dominant": _COLOR.get(hue, hue),
                "Mat_category_dominant": family[0] if isinstance(family, list) and family else "",
                "Mat_Tactility": material.get("Mat_Tactility", ""),
                "Surface_Pattern": color.get("Surface_Pattern", ""),
                **{key: shape.get(key, "") for key in ("Line_Style", "Corner_Type", "Visual_Mass", "Form_Support")},
                "demo_color": tuple(min(255, int(v)) for v in rgb.groups()) if rgb else "#bab2a4",
                "demo_label": f"{category} / {stem}",
            }


def photo_sources(root: Path):
    """Join only from the same product directory and explicit alternate filenames."""
    for path in sorted(root.rglob("*.json")):
        main = path.with_name(_MAIN_IMAGE_NAMES.get(path.stem, f"{path.stem}.png"))
        variants = [
            f for f in sorted(path.parent.glob(f"{path.stem}_*.png"))
            if f.stem.endswith(("_vr", "_vr_topview", "_vr_view", "_topview"))
        ]
        if not main.is_file():
            main = next((file for file in variants if file.stem.endswith(("_vr_view", "_vr"))), None)
            if main is None:
                continue
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
        model_id = str(meta.get("modelID", ""))
        if model_id.isdecimal() and (meta.get("category") in PRODUCT_NAMES or meta.get("category") in ALIAS_TO_CANONICAL.values()):
            yield path.stem, meta, [main, *(file for file in variants if file != main)]


def source_labels(root: Path) -> dict[str, dict]:
    archive = next(root.rglob("资产标签json.zip"), None)
    if not archive:
        return {}
    with ZipFile(archive) as data:
        return {Path(entry).stem: json.loads(data.read(entry)) for entry in data.namelist()
                if entry.startswith("json_data/") and entry.endswith(".json")}


def annotation_cache_path() -> Path:
    return PROJECT_ROOT / "data/local-demo/product-image-annotations.json"


def product_tags(annotation: dict) -> dict:
    globals_ = annotation.get("Global_Attributes") or {}
    color = globals_.get("Color_Pattern") or annotation.get("Color_Pattern") or {}
    material = globals_.get("Material_Tactility") or annotation.get("Material_Tactility") or {}
    geometry = annotation.get("Category_Specific_Features") or annotation.get("Form_Silhouette") or {}
    kind = annotation.get("Asset_Class", "")
    if isinstance(geometry.get(kind), dict):
        geometry = geometry[kind]
    hue = color.get("Hue_category_dominant", color.get("Hue", ""))
    family = material.get("Mat_Family") or []
    return {
        "Asset_Class": kind,
        "Hue_category_dominant": _COLOR.get(hue, hue),
        "Mat_category_dominant": material.get("Mat_category_dominant") or (family[0] if isinstance(family, list) and family else ""),
        "Tone_Level": color.get("Tone_Level", ""),
        "Mat_Tactility": material.get("Mat_Tactility", ""),
        "Surface_Pattern": color.get("Surface_Pattern", ""),
        **{key: geometry.get(key, "") for key in (
            "Line_Style", "Corner_Type", "Visual_Mass", "Form_Support",
            "Facade_Visibility", "Panel_Style", "Handle_Style", "Application_Area", "Texture_Scale",
        )},
    }


def load_photo_catalog(root: Path):
    labels = source_labels(root)
    cache = annotation_cache_path()
    overrides = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {}
    products, images = {}, {}
    for stem, meta, views in photo_sources(root):
        model_id = str(meta["modelID"])
        extra = overrides.get(model_id, {})
        from_vl = extra.get("sha256") == sha256(views[0].read_bytes()).hexdigest()
        annotation = extra.get("annotation", {}) if from_vl else labels.get(stem, {})
        source = "visual_retag" if from_vl else "original_archive" if annotation else "untagged"
        styles = meta.get("styleList") or []
        try:
            styles = ast.literal_eval(styles) if isinstance(styles, str) and styles.startswith("[") else styles
        except (SyntaxError, ValueError):
            styles = []
        if isinstance(styles, str):
            styles = [styles]
        name = str(meta.get("modelName") or stem)
        products[model_id] = {
            "modelID": model_id, "modelName": name, "category": meta["category"],
            "filePath": _path(model_id), "styleList": styles, "archive_source": "catalog",
            "spaceList": meta.get("spaceList"), "size": meta.get("size"),
            "label_source": source, "has_product_image": bool(annotation),
            "Dense_Caption": str(annotation.get("Dense_Caption") or ""),
            **product_tags(annotation),
            "demo_color": "#bab2a4", "demo_label": f"{stem} / #{model_id}",
        }
        images[model_id] = views
    return products, images


def load_catalog(categories: set[str]):
    root = materials_root()
    if not root:
        return {}, {}
    assets, views = load_photo_catalog(root)
    archive = next(root.rglob("资产标签json.zip"), None)
    if archive:
        extra = read_enrichment(archive, PROJECT_ROOT / "data/local-demo/archive-metadata.json")
        for item in _archived_tags(archive, categories):
            assets[item["modelID"]] = enrich_archived(item, extra.get(item["modelName"], {}))
    return assets, {model_id: files[0] for model_id, files in views.items()}
