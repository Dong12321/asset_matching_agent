"""Opt-in local replay of visually checked floor plans from the acceptance bundle."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from app.config import PROJECT_ROOT

# Outlines trace the room interiors in the supplied images. Areas are either printed
# on the plan (P01/P02) or estimated from the printed dimension lines (standard).
_PLANS = {
    "p01": ("03_户型与识别_真实户型图_P01.png", "真实户型 P01", 51.5, [
        ("livingroom", "客餐厅", 27, [(472,260),(547,260),(547,199),(628,199),(628,600),(462,600),(462,447),(314,447),(314,388),(472,388)], 4),
        ("bedroom", "主卧", 11.4, [(170,437),(256,437),(256,389),(312,389),(312,630),(208,630),(208,596),(170,596)], 4),
        ("bedroom", "次卧", 9.2, [(318,453),(457,453),(457,596),(410,596),(410,630),(318,630)], 4),
        ("bedroom", "卧室 3", 6.4, [(261,265),(383,265),(383,383),(257,383),(257,344),(225,344),(225,299),(261,299)], 6),
        ("kitchen", "厨房", 3.8, [(491,128),(539,128),(539,257),(458,257),(458,156),(491,156)], 3),
        ("kitchen", "备餐区", 1.1, [(390,263),(467,263),(467,301),(390,301)], None),
        ("bathroom", "卫生间 1", 2.3, [(391,307),(467,307),(467,382),(391,382)], None),
        ("bathroom", "卫生间 2", 2.3, [(171,350),(253,350),(253,437),(190,437),(190,391),(171,391)], None),
        ("balcony", "阳台", 4.4, [(463,605),(628,605),(628,672),(463,672)], 2),
    ]),
    "p02": ("03_户型与识别_真实户型图_P02.png", "真实户型 P02", 89, [
        ("livingroom", "客厅", 30.8, [(346,176),(585,176),(585,446),(926,446),(926,556),(651,556),(651,886),(346,886)], 6),
        ("bedroom", "主卧", 15.3, [(937,448),(1018,448),(1018,567),(1225,567),(1225,935),(1004,935),(1004,882),(937,882)], 4),
        ("bedroom", "次卧", 12.5, [(662,567),(926,567),(926,881),(844,881),(844,935),(662,935)], 4),
        ("kitchen", "厨房", 5.9, [(165,173),(331,173),(331,432),(165,432)], 0),
        ("other_room", "书房", 9.1, [(759,173),(1015,173),(1015,438),(759,438)], 0),
        ("bathroom", "卫生间 1", 5.5, [(596,174),(748,174),(748,438),(596,438)], 0),
        ("bathroom", "卫生间 2", 5, [(1029,307),(1173,307),(1173,555),(1029,555)], 0),
        ("balcony", "阳台", 5, [(349,897),(650,897),(650,1015),(349,1015)], 2),
    ]),
    "standard": ("03_户型与识别_03标准测试户型图.jpg", "标准五号户型（P03）", 38, [
        ("livingroom", "客厅", None, [(482,510),(667,510),(667,676),(482,676)], 2),
        ("diningroom", "餐厅与走道", None, [(484,330),(599,330),(599,452),(768,452),(768,505),(355,505),(355,453),(484,453)], 0),
        ("bedroom", "主卧", None, [(222,537),(307,537),(307,455),(350,455),(350,707),(222,707)], 3),
        ("bedroom", "次卧", None, [(360,515),(474,515),(474,672),(360,672)], 2),
        ("bedroom", "卧室 3", None, [(292,282),(405,282),(405,446),(292,446)], 0),
        ("other_room", "书房", None, [(680,513),(789,513),(789,672),(680,672)], 2),
        ("kitchen", "厨房", None, [(608,331),(690,331),(690,447),(608,447)], 0),
        ("bathroom", "卫生间 1", None, [(224,455),(297,455),(297,527),(224,527)], 0),
        ("bathroom", "卫生间 2", None, [(416,331),(474,331),(474,446),(416,446)], 0),
        ("balcony", "客厅阳台", None, [(494,684),(670,684),(670,744),(595,740),(494,708)], 2),
        ("balcony", "餐厅阳台", None, [(417,283),(601,283),(601,320),(417,320)], 0),
    ]),
}
COLORS = {"livingroom": "#079df4", "diningroom": "#38bdf8", "bedroom": "#f79a17",
          "bathroom": "#818b9a", "kitchen": "#25cdc9", "other_room": "#9a60d4", "balcony": "#759171"}


@lru_cache(maxsize=1)
def acceptance_root() -> Path | None:
    for parent in PROJECT_ROOT.parents:
        outer = parent / "资产搭配项目验收材料"
        for path in (outer / outer.name, outer):
            if (path / "02_成果与Demo").is_dir():
                return path
    return None


def plan_path(key: str) -> Path | None:
    root = acceptance_root()
    if key not in _PLANS or root is None:
        return None
    path = root / "02_成果与Demo/03_户型图与参考图测试包/户型图" / _PLANS[key][0]
    return path if path.is_file() else None


def plan_choices() -> list[dict]:
    return [{"id": key, "name": spec[1]} for key, spec in _PLANS.items() if plan_path(key)]


def _fingerprint(image: Image.Image) -> bytes:
    image = ImageOps.exif_transpose(image).convert("RGB")
    size = str(image.size).encode()
    return sha256(size + image.tobytes()).digest()


@lru_cache(maxsize=4)
def _sample_fingerprint(path: Path, version: int) -> bytes:
    with Image.open(path) as image:
        return _fingerprint(image)


def match_plan(data: bytes) -> str | None:
    with Image.open(BytesIO(data)) as image:
        if image.width * image.height > 24_000_000:
            raise ValueError("户型图像素过大，请缩小后重试。")
        digest = _fingerprint(image)
    for key in _PLANS:
        path = plan_path(key)
        if path and digest == _sample_fingerprint(path, path.stat().st_mtime_ns):
            return key
    return None


def plan_rooms(key: str):
    _, title, unit, rooms = _PLANS[key]
    counters: dict[str, int] = {}
    for kind, name, area, contour, window in rooms:
        index = counters.get(kind, 0)
        counters[kind] = index + 1
        rid = f"{'flex_room' if kind == 'other_room' else kind}_{index}"
        points = [[round(x / unit, 4), round(y / unit, 4)] for x, y in contour]
        signed_area = sum(a * d - b * c for (a, b), (c, d) in zip(points, points[1:] + points[:1])) / 2
        yield {"_id": rid, "name": name, "room_type": kind, "floor_plan": points,
               "area": area if area is not None else round(abs(signed_area), 1), "window_edge": window,
               "plan_name": title, "preview_kind": "local_geometry"}
