"""Isolated, network-free asset and scene providers for portfolio demos."""
from __future__ import annotations

import io
import asyncio
import hashlib
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from app.config import settings
from app.local_materials import BATH_VANITY, PRODUCT_NAMES, archived_layout, load_catalog
from app.local_portfolio import portfolio_products
from app.local_room_preview import render_room
from app.local_acceptance_plans import acceptance_root, COLORS, match_plan, plan_choices, plan_path, plan_rooms
from app.local_geometry_preview import render_geometry

router = APIRouter(prefix="/local-demo")
_ROOMS = (
    ("livingroom_0", "客厅 / 餐厅", "Living and dining room", (0, 0, 6, 5),
     ("sofa", "carpet", "tea_table", "dinning_table", "chair", "separate_sofa", "sofas_backgroundwall",
      "entrance_cabinet", "lighting", "tv", "local_side_table", "dinning_board")),
    ("bedroom_0", "主卧", "Bedroom", (6, 0, 10, 3), ("bed", "nightstand", "wardrobe", "carpet", "lighting", "curtain")),
    ("kitchen_0", "厨房", "Kitchen", (6, 3, 10, 5), ("lighting",)),
)
_CATEGORIES = {
    "sofa": ("沙发", "Sofa", "living_room_multi_person_sofa"),
    "carpet": ("地毯", "Rug", "Carpet"),
    "tea_table": ("茶几", "Coffee table", "living_room_side_table"),
    "bed": ("床", "Bed", "bed_tuoyuan"),
    "nightstand": ("床头柜", "Nightstand", "bedside_table_tuoyuan"),
    "wardrobe": ("衣柜", "Wardrobe", "wardrobe"),
    "lighting": ("灯具", "Pendant light", "kitchen_chandelier"),
    "dinning_table": ("餐桌", "Dining table", "living_room_dining_table"),
    "chair": ("餐椅", "Dining chair", "office_area_chair"),
    "desk": ("书桌", "Writing desk", "library_desk"),
    "book_cabinet": ("书柜", "Bookcase", "Library_Cabinet"),
    "separate_sofa": ("单人沙发", "Armchair", "living_room_single_sofa"),
    "sofas_backgroundwall": ("沙发背景墙", "Sofa feature wall", "31_Sofas_BackgroundWall"),
    "entrance_cabinet": ("玄关柜", "Entrance cabinet", "entrance_cabinet"),
    "tv": ("电视墙", "TV feature wall", "tv_wall"),
    "local_side_table": ("边几", "Side table", "local_side_table"),
    "dinning_board": ("餐边柜", "Dining sideboard", "dinning_board"),
    "curtain": ("窗帘", "Curtain", "curtain"),
}
_STYLES = (
    ("现代简约风", "Modern", "Grey", "#8795a6", "Rectilinear", "Standard", "简约利落，灰色"),
    ("奶油风", "Cream", "White_Cream", "#f2dfbc", "Curvilinear", "Chubby_Block", "奶油米白，温暖柔软不冷冰冰"),
    ("原木风", "Natural wood", "Brown", "#ba8a5e", "Rectilinear", "Standard", "原木，自然质感"),
    ("北欧风", "Nordic", "Beige_Taupe", "#cbb9a4", "Curvilinear", "Airy_Slim", "浅色，轻盈不厚重，空间显宽敞"),
    ("侘寂风", "Wabi-sabi", "Neutral", "#928578", "Rectilinear", "Standard", "安静沉稳，低饱和，不张扬"),
)


def _assets() -> dict[str, dict]:
    result = {}
    for i, (category, (cn, en, _)) in enumerate(_CATEGORIES.items()):
        for j, (style, label, hue, color, line, mass, description) in enumerate(_STYLES):
            model_id = str(100000 + i * 100 + j)
            path = f"/Z/003Prod_Model_test_vrscene/LOCAL_DEMO/{category}_{model_id}.vrscene"
            result[model_id] = {
                "modelID": model_id, "modelName": f"{style}{cn}（演示）",
                "category": category, "filePath": path,
                "styleList": style, "Hue_category_dominant": hue,
                "Mat_category_dominant": (
                    "Fabric" if category in {"sofa", "carpet", "bed"} else
                    "Metal" if category == "lighting" else "Wood"
                ),
                "Line_Style": line, "Visual_Mass": mass, "Surface_Pattern": "Solid",
                "Corner_Type": "Rounded" if line == "Curvilinear" else "Sharp",
                "Spatial_Effect": "Expanding" if mass == "Airy_Slim" else "Neutral",
                "Dense_Caption": f"{style}{cn} {description}",
                "demo_label": f"{label} {en} / #{model_id}", "demo_color": color,
            }
    return result


_ASSETS = _assets()
_BY_PATH = {asset["filePath"]: asset for asset in _ASSETS.values()}
_THUMBNAILS: dict[str, Path] = {}


def furniture_name(category: str) -> str:
    return PRODUCT_NAMES.get(category, _CATEGORIES.get(category, (category,))[0])


def product_image_url(model_id: str) -> str:
    return f"{settings.API_PREFIX}/local-demo/thumbnail/{model_id}" if model_id in _THUMBNAILS else ""


def generated_product(model_id: str) -> bool:
    return _ASSETS.get(model_id, {}).get("image_source") == "generated_portfolio"


def route_text(text: str) -> dict:
    if re.match(r"^\s*(渲染|看看|展示)", text) and not re.search(r"换|改|调整", text):
        rooms = [rid for rid, cn, *_ in _ROOMS if cn in text or rid in text]
        if "卧室" in text and "bedroom_0" not in rooms:
            rooms.append("bedroom_0")
        return {"intent": "query", "query_type": "render", "rooms": rooms}
    # shortcut: rules cover the built-in demo vocabulary; use a configured model for free-form input.
    if re.search(r"换|改为|改成|调整|一点|别太|宽敞|厚重|风格|奶油|奶柔|侘寂|沉稳|温馨|做成|弄成|做得", text):
        if not text.startswith("我选中了房间"):
            return {"intent": "style_match"}
    return {"intent": "chat"}


def _records(filters: dict | None) -> list[dict]:
    def matches(asset, key, expected):
        actual = asset.get(key)
        return expected in actual if isinstance(actual, list) else actual == expected

    return [
        {"id": model_id, "payload": asset}
        for model_id, asset in _ASSETS.items()
        if all(matches(asset, key, value) for key, value in (filters or {}).items())
    ]


def _payload_search(filters=None, limit=20, offset=None):
    results = _records(filters)
    start = next((i + 1 for i, item in enumerate(results) if item["id"] == offset), 0)
    page = results[start:start + limit]
    return {
        "items": page, "total": len(results) if offset is None else None,
        "next_offset": page[-1]["id"] if page and start + len(page) < len(results) else None,
    }


def _get_asset(model_id):
    key = str(model_id)
    return {"id": key, "payload": _ASSETS[key]} if key in _ASSETS else None


def _terms(text: str) -> Counter:
    chars = re.sub(r"\W+", "", text.lower())
    return Counter(chars[i:i + 2] for i in range(len(chars) - 1))


def _search(query, filters=None, limit=20, threshold=0.7):
    # shortcut: local character-bigram similarity, not the production embedding model.
    terms = _terms(query)
    scored = []
    for item in _records(filters):
        payload = item["payload"]
        doc = _terms(" ".join(str(payload.get(key, "")) for key in (
            "Dense_Caption", "styleList", "Hue_category_dominant", "Mat_category_dominant", "demo_label",
        )) + furniture_name(payload["category"]))
        length = math.sqrt(sum(n * n for n in terms.values()) * sum(n * n for n in doc.values()))
        score = sum(terms[token] * count for token, count in doc.items()) / length if length else 0.0
        if score >= threshold:
            scored.append({**item, "score": score})
    return sorted(scored, key=lambda item: -item["score"])[:limit]


def _initial_furniture(categories, style):
    styles = {4: "奶油风", 6: "原木风", 9: "现代简约风"}
    furniture = []
    for category in categories:
        asset = next(
            a for a in _ASSETS.values()
            if a["category"] == category and a["styleList"] == styles.get(style, "现代简约风")
        )
        furniture.append({"_id": asset["filePath"], "category": _CATEGORIES[category][2]})
    return furniture


def _layout(style: int = 0) -> dict:
    rooms = []
    for room_id, name, _, (x, y, x2, y2), categories in _ROOMS:
        rooms.append({
            "_id": room_id, "name": name, "room_type": room_id.rsplit("_", 1)[0],
            "area": (x2 - x) * (y2 - y),
            "floor_plan": [[x, y], [x2, y], [x2, y2], [x, y2]],
            "rule_furniture": _initial_furniture(categories, style),
        })
    return {
        "scale": 1, "rooms": rooms,
        "viewports": [{"room_id": rid, "name": cn, "type": "normal"} for rid, cn, *_ in _ROOMS],
    }


def _material_layout(style: int = 0) -> dict:
    from copy import deepcopy

    source = archived_layout()
    if not source:
        raise HTTPException(404, "未找到资料户型压缩包")
    # Preserve archived geometry. Place a small explicit set of demo slots, not a reconstruction of all original assets.
    result = _layout(style)
    counters: Counter = Counter()
    templates = {room["room_type"]: room for room in result["rooms"]}
    room_names = {
        "livingroom": "客厅 / 餐厅", "kitchen": "厨房", "bedroom": "卧室",
        "bathroom": "卫生间", "balcony": "阳台", "other_room": "书房",
    }
    rooms = []
    for row in source["rooms"]:
        kind = row["room_type"]
        i = counters[kind]
        counters[kind] += 1
        room_id = f"{kind}_{i}"
        points = row["floor_plan"]
        area = abs(sum(x * v - u * y for (x, y), (u, v) in zip(points, points[1:] + points[:1]))) / 2
        name = room_names.get(kind, kind)
        if kind == "bedroom":
            name = "主卧" if i == 0 else "儿童房 / 次卧"
        if kind == "other_room":
            room_id = "flex_room_0"
        room = {
            "_id": room_id, "source_room_id": row["_id"], "room_type": kind, "name": name,
            "floor_plan": points, "area": area,
            "rule_furniture": deepcopy(templates.get(kind, {}).get("rule_furniture", [])) if i == 0 else [],
        }
        if kind == "bedroom" and i == 1:
            room["rule_furniture"] = _initial_furniture(("bed", "wardrobe", "carpet", "lighting", "curtain"), style)
        if kind == "other_room":
            room["rule_furniture"] = _initial_furniture(("desk", "book_cabinet", "chair", "lighting"), style)
        if kind == "bathroom" and i == 0:
            for category in (BATH_VANITY, "卫浴/马桶", "卫浴/淋浴房"):
                initial = next((asset for asset in _ASSETS.values()
                                if asset["category"] == category and asset.get("has_product_image")
                                and asset.get("styleList") and "奶油风" not in asset["styleList"]), None)
                if initial:
                    room["rule_furniture"].append({"_id": initial["filePath"], "category": category})
        rooms.append(room)
    return {
        "source": "archive_001469", "scale": 1, "rooms": rooms,
        "viewports": [{"name": room["name"], "room_id": room["_id"], "type": "normal"}
                      for room in rooms if room["rule_furniture"]],
    }


@lru_cache(maxsize=8)
def _font(size):
    try:
        return ImageFont.truetype("msyh.ttc", size)
    except OSError:
        return ImageFont.load_default(size=size)


def _png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@lru_cache(maxsize=1)
def _sample() -> bytes:
    image = Image.new("RGB", (760, 450), "#182537")
    draw = ImageDraw.Draw(image)
    draw.text((40, 32), "LOCAL DEMO / SAMPLE FLOOR PLAN", font=_font(26), fill="#f4efe5")
    for i, (_, _, name, (x, y, x2, y2), _) in enumerate(_ROOMS):
        box = (40 + x * 68, 90 + y * 62, 40 + x2 * 68, 90 + y2 * 62)
        draw.rectangle(box, fill=("#dce7e1", "#ecdcc7", "#dbe3f0")[i], outline="#182537", width=4)
        draw.text((box[0] + 18, box[1] + 18), name, font=_font(22), fill="#182537")
    return _png(image)


@router.get("/floor-plan.png")
def sample_floor_plan():
    return Response(_sample(), media_type="image/png")


@lru_cache(maxsize=1)
def _material_sample() -> bytes:
    plan = _material_layout()
    image = Image.new("RGB", (760, 500), "#182537")
    draw = ImageDraw.Draw(image)
    draw.text((34, 24), "ARCHIVED FLOOR PLAN / 001469", font=_font(24), fill="#f4efe5")
    points = [point for room in plan["rooms"] for point in room["floor_plan"]]
    x0, y0 = min(x for x, _ in points), min(y for _, y in points)
    scale = min(685 / (max(x for x, _ in points) - x0), 400 / (max(y for _, y in points) - y0))
    for i, room in enumerate(plan["rooms"]):
        polygon = [(36 + (x - x0) * scale, 69 + (y - y0) * scale) for x, y in room["floor_plan"]]
        draw.polygon(polygon, fill=("#dce7e1", "#ecdcc7", "#dbe3f0", "#efdad9")[i % 4],
                     outline="#182537", width=3)
        center = tuple(sum(point[axis] for point in polygon) / len(polygon) for axis in (0, 1))
        draw.text(center, room["name"], anchor="mm", font=_font(14), fill="#182537")
    return _png(image)


@router.get("/archive-floor-plan.png")
def sample_archive_floor_plan():
    return Response(_material_sample(), media_type="image/png")


@router.get("/acceptance-floor-plan/{key}")
def acceptance_floor_plan(key: str):
    path = plan_path(key)
    if not path:
        raise HTTPException(404, "没有找到验收户型")
    return FileResponse(path)


@router.get("/acceptance-render-reference")
def acceptance_render_reference():
    root = acceptance_root()
    path = root / "04_前端可运行演示包/dist/demo-assets/living_init.png" if root else None
    if not path or not path.is_file():
        raise HTTPException(404, "没有找到归档效果图")
    return FileResponse(path)


@router.get("/layout-preview/{key}.png")
def local_layout_preview(key: str):
    try:
        rooms = DemoPlatform()._load(key)["rooms"]
    except (ValueError, FileNotFoundError, KeyError):
        raise HTTPException(404, "没有找到户型语义图") from None
    image = Image.new("RGB", (640, 480), "#111827")
    draw = ImageDraw.Draw(image)
    x0, x1, y0, y1 = _layout_bounds(rooms)
    scale = min(592 / (x1 - x0), 432 / (y1 - y0))
    for room in rooms:
        points = [(320 + (x-(x0+x1)/2)*scale, 240 + (y-(y0+y1)/2)*scale) for x,y in room["floor_plan"]]
        draw.polygon(points, fill=COLORS.get(room["room_type"], "#a1a1aa"), outline="#f3f4f6", width=2)
    return Response(_png(image), media_type="image/png")


def _layout_bounds(rooms):
    positions = [point for room in rooms for point in room["floor_plan"]]
    return (min(x for x,_ in positions), max(x for x,_ in positions),
            min(y for _,y in positions), max(y for _,y in positions))


def _acceptance_layout(key, style=0):
    rooms = list(plan_rooms(key))
    defaults = {room_id.rsplit("_", 1)[0]: cats for room_id, _, _, _, cats in _ROOMS}
    defaults.update(diningroom=("dinning_table", "chair", "lighting", "dinning_board"),
                    other_room=("desk", "book_cabinet", "chair", "lighting"))
    for room in rooms:
        kind = room["room_type"]
        cats = defaults.get(kind, ())
        if kind == "livingroom" and key == "standard":
            cats = tuple(cat for cat in cats if cat not in {"dinning_table","chair","dinning_board"})
        room["rule_furniture"] = _initial_furniture(cats, style)
        if kind == "bathroom":
            for category in (BATH_VANITY, "卫浴/马桶", "卫浴/淋浴房"):
                asset = next((row for row in _ASSETS.values() if row["category"] == category
                              and row.get("has_product_image")), None)
                if asset:
                    room["rule_furniture"].append({"_id": asset["filePath"], "category": category})
    return {"acceptance_plan": key, "scale": 1, "rooms": rooms,
            "viewports": [{"name": f"{room['name']}主视角", "room_id": room["_id"], "type": "normal"}
                          for room in rooms]}


@router.get("/media")
def media_info():
    return {"archive_floor_plan": bool(archived_layout()), "acceptance_plans": plan_choices(), "reference_images": [
        {"name": _ASSETS[mid]["modelName"], "url": product_image_url(mid)}
        for mid in [mid for mid in _THUMBNAILS if _ASSETS[mid]["category"] == BATH_VANITY
                    and "奶油风" in _ASSETS[mid]["styleList"]][:3]
    ], "living_references": [
        {"name": _ASSETS[mid]["modelName"], "url": product_image_url(mid)}
        for mid in ("910000000000", "910000000006", "910000000101") if generated_product(mid)
    ]}


@router.get("/thumbnail/{model_id}")
def sample_thumbnail(model_id: str):
    if model_id not in _THUMBNAILS:
        raise HTTPException(404, "找不到该缩略图")
    return FileResponse(_THUMBNAILS[model_id])


class DemoPlatform:
    """Implements the existing platform task contract without calling the platform."""

    @property
    def folder(self):
        folder = Path(settings.UPLOAD_DIR).parent / "scenes"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _save(self, value: dict) -> str:
        key = uuid4().hex
        (self.folder / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return key

    def _load(self, key: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("无效的本地演示任务编号")
        return json.loads((self.folder / f"{key}.json").read_text(encoding="utf-8"))

    async def submit_layout_recognition(self, floor_plan_img_url):
        name = urlsplit(floor_plan_img_url).path.rsplit("/", 1)[-1]
        if re.fullmatch(r"floor_plan_[0-9a-f]{32}\.(png|jpg|jpeg)", name, re.I) and (file := Path(settings.UPLOAD_DIR) / name).is_file():
            uploaded = file.read_bytes()
            if uploaded == _sample():
                return self._save(_layout())
            if archived_layout() and uploaded == _material_sample():
                return self._save(_material_layout())
            try:
                key = await asyncio.to_thread(match_plan, uploaded)
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                raise ValueError("户型图无法读取，请使用有效的 PNG 或 JPG 图片。") from None
            if key:
                return self._save(_acceptance_layout(key))
        raise ValueError("此户型未做本地轮廓校核，请使用验收包的 P01、P02 或标准五号户型原图。未生成替代户型。")

    async def query_layout_recognition(self, task_id):
        layout = self._load(task_id)
        return self._done(layout_id=task_id, structural_info=layout,
                          result_img_url=f"{settings.API_PREFIX}/local-demo/layout-preview/{task_id}.png")

    async def submit_build_scene(self, layout_id, design_style=0):
        layout = self._load(layout_id)
        if design_style and not layout.get("modified"):
            if key := layout.get("acceptance_plan"):
                layout = _acceptance_layout(key, design_style)
            else:
                layout = _material_layout(design_style) if layout.get("source") else _layout(design_style)
        return self._save(layout)

    async def query_build_scene(self, task_id):
        scene = self._load(task_id)
        return self._done(scene_id=task_id, scene_version=1, viewports=scene["viewports"],
                          assets=[asset for room in scene["rooms"] for asset in room["rule_furniture"]])

    async def get_structural_info(self, scene_id, scene_version=1):
        scene = self._load(scene_id)
        return {"code": 0, "data": {"structural_info": json.dumps(scene), "viewports": scene["viewports"]}}

    async def write_layout_result(self, structural_info, **kwargs):
        layout = json.loads(structural_info)
        layout["modified"] = True
        return {"code": 200, "data": {"layout_id": self._save(layout)}}

    def _make_room_preview(self, scene_id: str, room_id: str) -> dict:
        room = next((room for room in self._load(scene_id)["rooms"] if room["_id"] == room_id), None)
        if room is None:
            raise ValueError("当前场景中没有该房间")
        state = json.dumps(room, sort_keys=True, ensure_ascii=False)
        is_geometry = room.get("preview_kind") == "local_geometry"
        task_id = hashlib.sha256((("geometry-v2:" if is_geometry else "perspective-v2:") + state).encode()).hexdigest()[:32]
        path = Path(settings.UPLOAD_DIR) / f"demo_{task_id}.png"
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            data = _png(render_geometry(room, _BY_PATH) if is_geometry else render_room(room, _BY_PATH, _THUMBNAILS))
            temp = path.with_suffix(f".{uuid4().hex}.tmp")
            temp.write_bytes(data)
            temp.replace(path)
        return {"task_id": task_id, "name": room.get("name") or room_id,
                "url": f"{settings.API_PREFIX}/chat/images/{path.name}",
                "has_furniture": bool(room.get("rule_furniture")), "geometry": is_geometry}

    async def room_preview(self, scene_id: str, room_id: str) -> dict:
        return await asyncio.to_thread(self._make_room_preview, scene_id, room_id)

    async def submit_viewport_render(self, scene_id, scene_version, viewport):
        return (await self.room_preview(scene_id, viewport["room_id"]))["task_id"]

    async def query_viewport_render(self, task_id):
        if not re.fullmatch(r"[0-9a-f]{32}", task_id):
            raise ValueError("无效的本地预览编号")
        return self._done(result_img_url=f"{settings.API_PREFIX}/chat/images/demo_{task_id}.png")

    @staticmethod
    def _done(**data):
        return {"task_status": 3, "task_result": {"data": data}}


def install_demo():
    from app.floor_plan.platform_client import platform_client
    from app.vector.payload_service import payload_service
    from app.vector.service import vector_service

    archived, thumbnails = load_catalog(set(_CATEGORIES))
    generated, samples = portfolio_products()
    archived.update(generated)
    thumbnails.update(samples)
    _ASSETS.update(archived)
    _THUMBNAILS.update(thumbnails)
    _BY_PATH.update({asset["filePath"]: asset for asset in archived.values()})
    demo = DemoPlatform()
    for name in (
        "submit_layout_recognition", "query_layout_recognition",
        "submit_build_scene", "query_build_scene", "get_structural_info",
        "write_layout_result", "submit_viewport_render", "query_viewport_render",
    ):
        setattr(platform_client, name, getattr(demo, name))
    payload_service.search = _payload_search
    payload_service.get_asset = _get_asset
    payload_service.get_assets_batch = lambda ids: {str(mid): _get_asset(mid) for mid in ids}
    payload_service.list_categories = lambda: sorted({asset["category"] for asset in _ASSETS.values()})
    payload_service.list_styles = lambda: sorted({
        style for asset in _ASSETS.values()
        for style in (asset["styleList"] if isinstance(asset["styleList"], list) else [asset["styleList"]])
        if style
    })
    vector_service.search = _search
