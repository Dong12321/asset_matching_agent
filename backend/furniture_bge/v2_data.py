"""Category-disjoint training sets. Catalog suggestions are weak labels, kept visible in audits."""
from collections import Counter
from itertools import combinations
from pathlib import Path
import random

from .catalog import NAMES, FIELDS, ZH, TRAIN, DEV, TEST

STYLES = ("原木风", "北欧风", "侘寂风", "奶油风", "现代简约风", "中古风", "法式风", "宋式美学风")
TERMS = {
    "Grey":"灰色", "White":"白色", "Black":"黑色", "Brown":"棕色", "Beige_Taupe":"米色",
    "Wood":"木头", "Fabric":"布面", "Stone":"石材", "Metal":"金属", "Leather":"皮革",
    "Rounded":"圆角", "Leggy":"细腿", "Solid":"素色", "Airy_Slim":"轻巧", "Sharp":"硬朗的棱角",
    "Chubby_Block":"厚实", "Soft_Wrapped":"软包", "Grounded":"落地", "Texture_Only":"素纹",
    "Curvilinear":"弧线", "Geometric":"几何花纹", "Green":"绿色",
}
MOOD = {
    "Airy_Slim": ("不压空间，看着轻一点", "小户型别显挤，视觉上轻薄些"),
    "Beige_Taupe": ("浅米调，给家里提提亮", "颜色别太深，往柔和的米色靠"),
    "Wood": ("暖一些，保留木头的自然质感", "自然木质的感觉"),
    "Leggy": ("留出底下的空间，好打扫", "下面透气点，用脚撑起来"),
    "Rounded": ("收一收棱角，看着柔和", "轮廓圆润，别有尖角"),
    "Solid": ("不要花里胡哨，一种颜色就好", "别用复杂图案，要纯色"),
    "Chubby_Block": ("厚重扎实一点", "敦实饱满，有分量"),
    "Grey": ("想要安静一点的灰调", "灰调，低调些"),
    "Soft_Wrapped": ("想要触感柔软的包边", "边角裹起来，摸着软一点"),
}
CONTRAST = {"Grey":"Brown","White":"Brown","Brown":"Grey","Beige_Taupe":"Grey","Wood":"Stone",
            "Fabric":"Leather","Stone":"Wood","Leather":"Fabric","Airy_Slim":"Chubby_Block",
            "Rounded":"Sharp","Leggy":"Grounded","Solid":"Geometric","Grounded":"Leggy"}


def attributes(a):
    return set(a["styleList"]) | {a[k] for k in FIELDS}


def matches(tags, facts):
    return all((t.lstrip("!") in facts) != t.startswith("!") for t in tags)


def build(assets, category, query, tags, kind, key):
    pool = [i for i,a in enumerate(assets) if a["category"] == category]
    positive = [i for i in pool if matches(tags,attributes(assets[i]))]
    return dict(id=key, query=query, kind=kind, tags=list(tags), pool=pool, positive=positive)


def fresh(assets):
    rows = []
    for n,line in enumerate(Path(__file__).with_name("v2_test.tsv").read_text("utf8").splitlines(),1):
        kind,category,q,tags = line.split("\t")
        if category not in TEST:
            raise ValueError(category)
        rows.append(build(assets,category,q,tags.split(),kind,f"fresh-{n:02d}"))
    return rows


def generate(assets, validation=False):
    rng = random.Random(153 if validation else 152)
    rows = []
    used = set()
    for cat in sorted(DEV if validation else TRAIN):
        name = NAMES[cat]
        group = [a for a in assets if a["category"]==cat]
        if not group:
            raise ValueError("Empty category "+cat)
        counts = Counter(t for a in group for t in attributes(a))
        fields = {a[k]:k for a in group for k in FIELDS}
        terms = [k for k in TERMS if counts[k]]
        def add(kind, q, *tags):
            if q in used:
                return False
            row = build(assets,cat,q,tags,kind,("dev" if validation else "train")+str(len(rows)))
            if not row["positive"] or len(row["positive"])>len(group)-3:
                return False
            rows.append(row)
            used.add(q)
            return True

        for s in STYLES:
            if not counts[s]:
                continue
            for text in ([f"{name}最好和{s}的房间搭得上",f"家里打算装成{s}。{name}也跟着走。"]
                         if validation else [f"我想把{name}换成{s}。", f"希望是{s}。{name}也照这个来。",
                                             f"整体定了{s}，请选一款{name}。", f"{name}要有{s[:-1]}的感觉。"]):
                add("style",text,s)
            choices = terms.copy()
            rng.shuffle(choices)
            count=0
            for t in choices:
                word=TERMS[t]
                phrase=MOOD[t][int(validation)] if t in MOOD else word
                q=(f"{name}我喜欢{s}的。能再找个{phrase}的吗？" if validation
                   else f"先按{s}搭配{name}。再{phrase}，风格不要变。")
                if not add("followup",q,s,t):
                    continue
                add("attribute",f"{word}的{s}{name}" if validation else f"帮我找{s}、{word}的{name}",s,t)
                count+=1
                if count >= (4 if validation else 7):
                    break
        for t in terms:
            word=TERMS[t]
            add("attribute",f"有没有{word}款的{name}" if validation else f"{name}给我挑个{word}的",t)
            if t in MOOD:
                add("mood",f"{name}，{MOOD[t][int(validation)]}。",t)
            other=CONTRAST.get(t)
            if other and counts[other]:
                reject=TERMS[other]
                add("negative",f"{name}不要{reject}，用{word}" if validation
                    else f"给我看{word}的{name}，排除{reject}。",t,"!"+other)
                add("revision",f"原先选的{reject}{name}不合适。重新找{word}的。" if validation
                    else f"想看看{reject}{name}。改一下，不要{reject}了，换成{word}。",t,"!"+other)
        pairs = list(combinations(terms,2))
        rng.shuffle(pairs)
        n=0
        for t,u in pairs:
            if fields[t]==fields[u]:
                continue
            q=(f"找{TERMS[t]}的{name}。再加一条，{TERMS[u]}。" if validation
               else f"{name}想选{TERMS[t]}的。还要{TERMS[u]}，前面的条件保留。")
            if add("followup",q,t,u):
                n+=1
            if n>=24:
                break
    return rows
