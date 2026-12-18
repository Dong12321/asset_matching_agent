"""style_match 全部常量.

来源: 原 app/chat/agent/tools/style_match.py 顶部 _* 散落的常量.
集中后便于:
- 单测中 patch 阈值/limit
- 跨模块共享 (避免循环 import)
- 后续按业务域拆分 (color/material/style/...)
"""
from __future__ import annotations

# cat_mapping 在父包 app.chat.agent.tools, 不在 style_match 子包
# 用绝对路径避免循环 import (避免触发 style_match/__init__.py)
from app.chat.agent.tools import cat_mapping

# ---------------------------------------------------------------------------
# 房间/资产池
# ---------------------------------------------------------------------------

# 默认搭配的目标房间
DEFAULT_ROOM_IDS: list[str] = ["livingroom_0", "kitchen_0", "bedroom_0"]


# ---------------------------------------------------------------------------
# Category 解析
# ---------------------------------------------------------------------------

# 1:1 严格映射: structural_info 里的乱码 cat → Qdrant 144 cat 之一
# 数据源: cat_mapping.py (甲方提供 2026-06-11)
STRUCT_CAT_TO_DB_CAT: dict[str, str] = cat_mapping.ALIAS_TO_CANONICAL

# 中文 → room id 前缀映射 (用于"卧室1" → "bedroom_0" 之类的容错)
ROOM_CN_HINTS: dict[str, list[str]] = {
    "客厅": ["livingroom"],
    "主卧": ["master_bedroom"],
    "次卧": ["secondary_bedroom"],
    "卧室": ["bedroom"],
    "卧式": ["bedroom", "master_bedroom"],   # 错别字兜底
    "儿童房": ["kid_room", "child_room"],
    "小孩房": ["kid_room", "child_room"],
    "客房": ["guest_bedroom"],
    "书房": ["study", "office", "library"],
    "厨房": ["kitchen"],
    "餐厅": ["dinning", "dining", "restaurant"],
    "卫生间": ["bathroom", "toilet", "washroom"],
    "浴室": ["bathroom"],
    "厕所": ["bathroom", "toilet"],
    "阳台": ["balcony"],
    "玄关": ["entrance", "foyer"],
    "门厅": ["entrance", "foyer"],
    "走廊": ["corridor", "hallway"],
    "衣帽间": ["cloakroom", "wardrobe_room"],
    "储物间": ["storage", "storeroom"],
    "健身房": ["gym"],
    "影音室": ["media_room", "theater"],
    "茶室": ["tea_room"],
}

# ---------------------------------------------------------------------------
# 检索参数
# ---------------------------------------------------------------------------

# 每个资产最多候选数 (避免 LLM 选优时 token 爆炸)
MAX_CANDIDATES_PER_ASSET: int = 6

# ---------------------------------------------------------------------------
# 完整可选 category 列表 (144 个)
# ---------------------------------------------------------------------------

ALL_CATEGORIES: list[str] = [
    "gym", "健身类/动感单车", "健身类/器材小件", "健身类/跑步机",
    "卧室观影区/观影幕布",
    "卫浴/复合型洗衣机柜", "卫浴/毛巾架", "balcony_cabinet",
    "卫浴/浴室柜", "卫浴/浴缸", "卫浴/浴霸",
    "卫浴/淋浴房", "卫浴/淋浴房地垫",
    "卫浴/马桶", "卫浴/马桶套组",
    "卫浴用品/晾衣架",
    "厨房/不包含玻璃门的门板", "厨房/不带把手的抽面", "table_island_station",
    "厨房/带把手的抽面", "厨房/带把手的门板", "厨房/带玻璃的门板",
    "厨房/水槽", "厨房/水龙头", "厨房/煤气灶", "厨房/独立吧台",
    "厨房/门板", "厨房/门板（右下）", "厨房/门板（左上）", "厨房/门板（左下）",
    "厨房用品/刀具组合", "厨房用品/咖啡机组合", "厨房用品/挂件",
    "厨房用品/砧板", "厨房用品/调味瓶", "厨房用品/锅具", "厨房用品/食品组合",
    "厨房电器/单开门冰箱", "厨房电器/厨房小家电", "厨房电器/双开门冰箱",
    "厨房电器/油烟机", "厨房电器/洗碗机", "厨房电器/蒸烤款天然气组合", "厨房电器/通用电器",
    "吊柜/单上翻门柜（木门、玻璃门）", "吊柜/单门吊柜",
    "吊柜/双上翻门（木门、上木下玻璃门）",
    "吊柜/吊柜转角柜(右)", "吊柜/吊柜转角柜(左)", "吊柜/吊柜转角部分",
    "吊柜/对开门吊柜", "吊柜/对开门转角吊柜(右)", "吊柜/对开门转角吊柜(左)",
    "吊柜/开放吊柜", "吊柜/烟机柜", "吊柜/玻璃门吊柜",
    "地板砖/柔光砖",
    "地柜/上两小下一大抽屉柜", "地柜/上微波下小抽地柜",
    "地柜/单带门配件地柜", "地柜/单开门地柜", "地柜/双开门地柜",
    "地柜/地柜转角柜(右)", "地柜/地柜转角柜(左)", "地柜/地柜转角部分",
    "地柜/开放地柜", "地柜/水槽柜",
    "地柜/水槽转角双开门柜（右）", "地柜/水槽转角双开门柜（左）",
    "地柜/灶具柜", "地柜/灶具转角双开门柜（右）", "地柜/灶具转角双开门柜（左）",
    "宠物类/宠物柜", "宠物类/猫爬架",
    "small_carpet", "carpet",
    "布艺软饰/坐垫", "布艺软饰/百叶窗帘", "curtain", "布艺软饰/窗帘",
    "nightstand", "柜架/书架", "book_cabinet", "storage_cabinet",
    "柜架/卧室单柜", "柜架/器材展示架", "柜架/壁柜",
    "柜架/复合型书柜", "柜架/复合型电视柜", "柜架/收纳架",
    "entrance_cabinet", "tv", "柜架/矮柜", "柜架/花架", "柜架/茶柜",
    "wardrobe", "柜架/装饰柜", "柜架/飘窗柜", "柜架/飘窗薄柜",
    "dinning_board", "desk", "dressing_area_finished_table", "table",
    "桌几/电竞桌", "桌几/端景条案", "桌几/茶几", "桌几/餐桌",
    "chair", "dressing_area_chair", "椅凳/电竞椅",
    "tatami_desk", "tatami_storage_cabinet", "kid_room_tatami_storage_cabinet_modify",
    "tatami_bed", "kid_room_tatami_bed_modify", "tatami_bedclothes",
    "tatami_chair", "tatami_light_tuoyuan", "tatami_curtain",
    "tatami_wardrobe", "kid_room_tatami_wardrobe_modify",
    "separate_sofa", "沙发/单人沙发", "沙发/卡座",
    "灯具/台灯", "lighting",
    "灯具/吊顶灯", "灯具/吸顶灯", "灯具/明装射灯", "灯具/明装筒灯",
    "灯具/灯带", "灯具/落地灯", "灯具/铝扣板灯光",
    "电器/生活电器", "窗/矩形窗", "Library_Desk", "组合/卫浴组合",
    "bed", "组合/桌几组合", "sofa", "tea_table", "dinning_table",
    "bed_backgroundwall", "sofas_backgroundwall", "背景墙板/电竞房背景墙",
    "tv_backgroundwall",
    "装饰元素/儿童玩具", "装饰元素/墙饰", "装饰元素/挂画",
    "装饰元素/摆件", "装饰元素/洞洞板",
    "门/入户门", "门/单开门", "门/普通门", "门/门套线",
    "阳台儿童娱乐区/其他物件", "阳台儿童娱乐区/玩具柜", "阳台儿童娱乐区/玩具桌",
    "饰品组合/挂画组合",
    "高柜/上小抽下双抽单门单电高柜", "高柜/冰箱高柜", "高柜/单门高柜",
    "鲜花园艺/绿植",
]
