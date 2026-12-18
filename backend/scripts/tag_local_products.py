"""Index existing product tags; only send missing or suspect labels for model review when requested."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from app.config import PROJECT_ROOT, settings
from app.local_materials import annotation_cache_path, photo_sources, source_labels, load_photo_catalog, materials_root
from app.tagging.annotation_engine import annotation_engine


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotate-missing", action="store_true", help="Use the configured visual model for missing or suspect original tags")
    args = parser.parse_args()
    if not settings.LOCAL_DEMO:
        parser.error("Set AMA_LOCAL_DEMO=1 for this local tool.")
    root = materials_root()
    if root is None:
        parser.error("No source materials directory. Check LOCAL_DEMO_MATERIALS.")
    if args.annotate_missing and not settings.VL_API_KEY:
        parser.error("No local visual model key configured.")
    labels = source_labels(root)
    cache_path = annotation_cache_path()
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    failed = 0
    for stem, meta, images in photo_sources(root):
        model_id = str(meta["modelID"])
        # This original label treats a false-colour ceiling diagram as plush fabric.
        suspect = stem == "bathroom_ceiling_000001"
        if not args.annotate_missing or (stem in labels and not suspect):
            continue
        digest = sha256(images[0].read_bytes()).hexdigest()
        if cache.get(model_id, {}).get("sha256") == digest:
            continue
        try:
            with Image.open(images[0]) as original:
                rgba = original.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
                image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, "JPEG", quality=85)
            annotation = annotation_engine.annotate_image_base64(
                base64.b64encode(buffer.getvalue()).decode("ascii"), category_hint=meta["category"],
            )
            if not isinstance(annotation, dict) or not annotation.get("Asset_Class") or not annotation.get("Dense_Caption"):
                raise ValueError("Incomplete visual annotation")
            if suspect:
                # Only a false-colour top view is available; do not record its colour/material as fact.
                annotation.pop("Global_Attributes", None)
                annotation["Dense_Caption"] = (
                    "A ceiling component represented in a plan-view diagram. Its physical surface colour "
                    "and material cannot be verified from the diagram."
                )
            cache[model_id] = {"sha256": digest, "model": settings.VL_MODEL, "annotation": annotation}
            save_json(cache_path, cache)
            print(f"Tagged {model_id} {stem}", flush=True)
        except Exception as exc:
            failed += 1
            print(f"Failed {model_id} {stem}: {type(exc).__name__} HTTP {getattr(getattr(exc, 'response', None), 'status_code', '-')}", flush=True)

    products, images = load_photo_catalog(root)
    manifest = []
    for model_id, product in products.items():
        issues = [name for name, present in (
            ("未登记风格", product["styleList"]),
            ("无可核验长宽高", all((product["size"] or {}).get(k, 0) for k in ("length", "width", "height"))),
            ("图片无法核验真实主色", product["Hue_category_dominant"] and product["Hue_category_dominant"] != "Multi"),
            ("无可核验主材质", product["Mat_category_dominant"]),
        ) if not present]
        manifest.append({
            **{k: v for k, v in product.items() if k not in {"filePath", "demo_color", "demo_label"}},
            "images": [str(image.relative_to(root)) for image in images[model_id]],
            "validation_notes": issues,
        })
    result_path = PROJECT_ROOT / "data/local-demo/product-tags.json"
    save_json(result_path, manifest)
    print(len(products), "assets", sum(map(len, images.values())), "image files", dict(Counter(p["label_source"] for p in products.values())))
    print(result_path)
    return int(failed != 0)


if __name__ == "__main__":
    raise SystemExit(main())
