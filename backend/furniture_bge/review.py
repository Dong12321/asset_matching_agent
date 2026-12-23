"""Build a human-readable result and block regressions automatically."""
import json

from .catalog import save


def select(groups):
    return "base" if any(
        g["lost"] or g["tuned"]["mrr10"] < g["base"]["mrr10"]
        or g["tuned"]["hit5"] < g["base"]["hit5"] for g in groups.values()
    ) else "tuned"


def report(out):
    def read(file):
        return json.loads((out/file).read_text("utf-8"))
    stats = read("metrics.json")
    logs = read("epochs.json")
    records = read("archive-metadata.json")["records"]
    coverage = read("practice-coverage.json")
    assets = read("catalog.json")
    train = read("train.json")
    triples = []
    for row in train:
        def desc(i):
            return dict(id=assets[i]["modelID"], name=assets[i]["modelName"])
        triples.append(dict(query=row["query"], tags=row["tags"],
                            positives=[desc(i) for i in row["positive"]],
                            negatives=[desc(i) for i in row["negatives"]]))
    (out/"triples.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in triples),
                                     encoding="utf-8")
    def count(key):
        return sum(bool(r[key]) for r in records.values())
    use = "原模型" if stats["selected"] == "base" else "微调模型"
    lines = ["# 家具检索实验", "", f"本地检索默认使用**{use}**。候选必须在每组测试中保持 Hit@5 和 MRR@10，且不能丢失原先前五命中的题。此规则仅控制实验脚本。",
             "", "## 资产与训练", "",
             f"- {len(records)} 件归档资产，{count('rows')} 件按文件名和目录对应原表，{count('styles')} 件有表内风格，{count('size')} 件有完整正尺寸，{count('conflict')} 件重复记录存在冲突，已跳过冲突字段。",
             "- 归档原有英文描述推断和原木外观建议仅作检索提示。原木外观根据木质、色调、英文木种线索推断，不证明实物材质或设计风格。目录里的编号是本地标识。",
             f"- 仅按表内风格判定时，原任务有 {len(coverage['gaps'])} 项没有合格候选。另附 16 件自行建模的练习家具，仍缺 {len(coverage['missing'])} 项。未将练习资产用于训练、验证或主测试。",
             f"- 分品类隔离，训练 {stats['train']} 条，验证 {stats['dev']} 条。训练样本由标签生成，每次抽一个正例，配五个同品类困难负例。训练最后一层前馈网络的输出矩阵，LoRA 秩 16，随机种子 42。按验证集 MRR@10 选择第 {stats['epoch']} 轮。",
             f"- 重新编码全库，导出 ONNX 和训练计算的向量最大绝对误差 {stats['max_export_error']:.3g}。未调用付费模型。", "",
             "## 同一批候选的比较", "",
             "| 数据集 | 模型 | 有合格候选 | 首位命中 | 前五命中 | MRR@10 |",
             "|---|---|---:|---:|---:|---:|"]
    changes = []
    def line(group,label,r):
        n=r["n"]
        lines.append(f"| {group} | {label} | {r['covered']}/{n} | {r['hit1']}/{n} | {r['hit5']}/{n} | {r['mrr10']:.4f} |")
    line("验证集","原模型",logs[0])
    line("验证集","微调",logs[stats["epoch"]])
    for k,name in [("manual","新增口语题"),("legacy","原任务，含推断风格"),("verified","原任务，仅认可表内风格")]:
        g=stats["groups"][k]
        line(name,"原模型",g["base"])
        line(name,"微调",g["tuned"])
        details=read(k+"-ranks.json")
        for a,b in zip(details["base"],details["tuned"]):
            if a["id"] in g["lost"] + g["gained"]:
                changes.append(dict(group=name,query=a["query"],id=a["id"],base=a["rank"],tuned=b["rank"]))
    save(out/"regressions.json",[x for x in changes if (x["tuned"] or 11)>5])
    lines.extend(["","口语题是依据目录编写的 36 个测试问题，按全部指定属性判断。原任务共 20 场景 48 子任务，后两组是同一批问题的两种评分方式。两者向量输入相同，仅认可表内风格时收紧的是判分条件。已知品类，不评测品类识别、图片、尺寸适配或最终设计质量。", "",
                  "## 前五得失明细", "", "未中表示前十没有合格结果。", "",
                  "| 组别与编号 | 用户表达 | 原排名 | 微调后 |","|---|---|---:|---:|"])
    for x in changes:
        lines.append(f"| {x['group']} · {x['id']} | {x['query']} | {x['base'] or '未中'} | {x['tuned'] or '未中'} |")
    lines.extend(["", "## 继续实验", "", "检查退步样本的近邻，补充跨品类的自然语言训练表达。保留本轮问题做回归。下一轮另收未见过的真实需求，在独立数据上验收。",
                  "", "[训练样本](triples.jsonl) · [每轮记录](epochs.json) · [回归记录](regressions.json) · [练习资产](practice.zip) · [覆盖清单](practice-coverage.json)"])
    (out/"评测报告.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
