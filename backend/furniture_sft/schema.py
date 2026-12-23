"""Compact, constrained wire format. Each field occupies exactly one Qwen token."""
from dataclasses import dataclass
from pathlib import Path
import json

ACTIONS = {"改":"style_match","查":"assets","渲":"render","状":"status",
           "房":"rooms","图":"image_analysis","聊":"chat"}
ROOMS = {"无":None,"客":"客厅","卧":"卧室","餐":"餐厅","书":"书房","厨":"厨房","多":"多个房间"}
ITEMS = {"无":None,"沙":"sofa","床":"bed","毯":"carpet","桌":"dinning_table","椅":"chair",
         "衣":"wardrobe","灯":"lighting","几":"tea_table","写":"desk","架":"book_cabinet","多":"multiple"}
EXCLUSIONS = {"无":None,"皮":"Leather","布":"Fabric","木":"Wood","石":"Stone","金":"Metal"}
SLOTS = (ACTIONS, ROOMS, ITEMS, EXCLUSIONS)
SYSTEM = (
    "你是家居对话路由器。只答四个字，按以下顺序。"
    "一、改搭配，查现有家具，渲出图，状查进度，房列房间，图问已有图片，聊闲聊。"
    "二、目标房间客卧餐书厨多无。三、目标家具沙发用沙，床、毯、桌、椅、衣柜用衣、灯、茶几用几、书桌用写、书柜用架、多、无。"
    "四、排除材质皮布木石金无。未提用无，指代沿用上文，保留不动的对象不算目标。"
    "例：把客厅沙发换掉，不要皮的，答改客沙皮。"
)
PREFIX = "<|im_start|>system\n" + SYSTEM + "<|im_end|>\n<|im_start|>user\n"
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n"


@dataclass(frozen=True)
class Example:
    text: str
    code: str
    history: str = ""

    def __post_init__(self):
        parse(self.code)

    def prompt(self):
        prefix = "上文：" + self.history + "\n" if self.history else ""
        return prefix + "当前：" + self.text + SUFFIX


def parse(code):
    if len(code) != 4 or not all(k in slot for slot,k in zip(SLOTS,code)):
        raise ValueError("Invalid four-field prediction")
    task,room,item,exclude=code
    intent=ACTIONS[task] if task in "改聊" else "query"
    return dict(intent=intent,query_type=ACTIONS[task] if intent=="query" else None,
                room=ROOMS[room],category=ITEMS[item],excluded_material=EXCLUSIONS[exclude])


def load_cases(name):
    rows=[]
    for line in Path(__file__).with_name(name+".tsv").read_text("utf8").splitlines():
        if line.strip():
            code,*parts=line.split("\t")
            if len(parts) not in (1,2):
                raise ValueError(line)
            rows.append(Example(parts[-1],code,parts[0] if len(parts)==2 else ""))
    return rows


def project_cases():
    path=Path(__file__).parents[1]/"tests/fixtures/acceptance_cases.jsonl"
    rows=[]
    for line in path.read_text("utf8").splitlines():
        if not line.strip():
            continue
        case=json.loads(line)
        seq=[]
        for turn in case["turns"]:
            rows.append((case["case_id"]," ".join(seq),turn["user_input"]))
            seq.append(turn["user_input"])
    return rows
