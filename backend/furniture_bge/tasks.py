"""Fixed supervision and scoring. Suggestions never count as gold for the new holdout."""
import json
import random
from itertools import combinations
from pathlib import Path

import numpy as np

from .catalog import NAMES, FIELDS, ZH, TRAIN, DEV, TEST, PROJECT_ROOT

SYNONYMS = dict(Grey="灰调", Brown="棕褐色", Beige_Taupe="米色系", Multi="混色", Wood="木头做的",
                Fabric="布面的", Stone="石头材质", Rounded="圆角", Sharp="方正利落",
                Soft_Wrapped="边缘有软包", Airy_Slim="看起来很轻巧", Chubby_Block="厚实一点",
                Standard="体量适中", Solid="不要花纹", Leggy="带细腿", Grounded="贴地的",
                Smooth_Sleek="表面平滑", Rectilinear="线条笔直", Curvilinear="有弧线")
PATTERNS = ["换个{}，要{}", "帮我挑一件{}，偏好{}", "{}能找个{}的吗", "给家里选{}，希望是{}"]


def truth(a):
    return set(a["verified_styles"] + [a[k] for k in FIELDS])


def build(pool, assets, query, tags, key):
    positive = [j for j in pool if set(tags) <= truth(assets[j])]
    return dict(id=key, query=query, tags=list(tags), pool=pool, positive=positive)


def synthetic(assets, split, seed=42):
    rng = random.Random(seed)
    categories = TRAIN if split == "train" else DEV
    rows = []
    for cat in sorted(categories):
        pool = [i for i, a in enumerate(assets) if a["category"] == cat]
        seen = set()
        for i in pool:
            a = assets[i]
            if not a["verified_styles"]:
                continue
            tags = [t for t in (a[k] for k in FIELDS) if t in ZH]
            style = rng.choice(a["verified_styles"])
            choices = [(style, t) for t in tags] + list(combinations(tags, 2))
            rng.shuffle(choices)
            count = 0
            for pair in choices:
                if pair in seen:
                    continue
                words = [SYNONYMS.get(t, ZH.get(t, t)) if rng.random() < .5 else ZH.get(t, t) for t in pair]
                query = rng.choice(PATTERNS).format(NAMES[cat], "、".join(words))
                row = build(pool, assets, query, pair, f"{split}-{len(rows):04d}")
                if len(row["positive"]) > len(pool) * .45 or len(pool)-len(row["positive"]) < 5:
                    continue
                seen.add(pair)
                rows.append(row)
                count += 1
                if count == 2:
                    break
    if not rows:
        raise ValueError("Missing labeled examples for " + split)
    return rows


def holdout(assets):
    rows = []
    for idx, line in enumerate(Path(__file__).with_name("holdout.tsv").read_text("utf-8").splitlines()):
        cat, query, tags = line.split("\t")
        assert cat in TEST
        pool = [i for i, a in enumerate(assets) if a["category"] == cat]
        rows.append(build(pool, assets, query, tags.split(), f"manual-{idx+1:02d}"))
    return rows


def legacy(assets, source):
    rows = []
    file = PROJECT_ROOT/"tests/fixtures/acceptance_cases.jsonl"
    for line in file.read_text("utf-8").splitlines():
        case = json.loads(line)
        history = []
        for turn in case["turns"]:
            history.append(turn["user_input"])
            exp = turn["expected"]
            tasks = [(room, [k]) for room, cats in exp["required_focus"].items() for k in cats]
            for room, rule in exp["required_any_focus"].items():
                assert rule["min_categories"] == 1
                tasks.append((room, rule["allowed_categories"]))
            rule = exp["semantic_acceptance"]
            for room, cats in tasks:
                assert set(cats) <= TEST
                pool = [i for i, a in enumerate(assets) if a["category"] in cats]
                positives = []
                for i in pool:
                    a = assets[i]
                    styles = [a["original_style"]] if source == "original" else a[source]
                    hits = [k for k, vals in rule["acceptable_tags"].items()
                            if set(vals).intersection(styles if k == "styleList" else [a.get(k)])]
                    if len(hits) >= rule["min_hits"] and ("styleList" not in rule["acceptable_tags"] or "styleList" in hits):
                        positives.append(i)
                uid = f"{case['case_id']}.{turn['turn_id']}.{room}.{'+'.join(cats)}"
                rows.append(dict(id=uid, query=" ".join(history), pool=pool, positive=positives))
    assert len(rows) == len({r["id"] for r in rows}) == 48
    return rows


def measure(rows, q, d):
    trace = []
    for row, vec in zip(rows, q, strict=True):
        pool = row["pool"]
        top = [pool[i] for i in np.argsort(-(d[pool] @ vec), kind="stable")[:10]]
        rank = next((j for j, i in enumerate(top, 1) if i in row["positive"]), None)
        trace.append(dict(id=row["id"], query=row["query"], top=top, rank=rank, relevant=len(row["positive"])))
    n = len(trace)
    ranks = [item["rank"] or 99 for item in trace]
    return dict(n=n, covered=sum(bool(r["positive"]) for r in rows), hit1=ranks.count(1),
                hit5=sum(r <= 5 for r in ranks), mrr10=round(sum(1/r for r in ranks if r <= 10)/n, 6)), trace
