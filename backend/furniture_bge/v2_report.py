"""Render counts, rank shifts and release decision from the saved runs."""
import json


def report(out):
    def read(name):
        return json.loads((out/name).read_text("utf8"))

    m=read("metrics.json")
    selected="原模型" if m["selected"]=="base" else "第二版"
    lines=["# 家具检索第二版验收", "", f"默认建议保留{selected}。沿用第一版门槛，任何一组前五命中数或 MRR@10 下降，或丢失原先前五命中的题，都不自动切换。实验不会修改线上服务。", "",
           f"训练 {m['train_size']} 条，验证 {m['dev_size']} 条。按验证 Hit@5 与 MRR@10 之和选第 {m['fit']['epoch']} 轮。导出后重新编码全部商品，向量最大绝对误差 {m['max_error']:.2g}。",
           "原模型、第一版、第二版使用同一目录，同一品类范围和同一套判分规则。新题由助手按目录构造，按全部条件匹配。原任务来自 20 个场景，部分子任务共享历史。两种原任务评分口径不可相加。这里只测排序，输入已知品类和拼接后的用户消息，未评测路由、条件提取或最终画面。",
           "", "## 检索结果", "", "| 题组 | 模型 | 首位命中 | Hit@5 | MRR@10 |", "|---|---|---:|---:|---:|"]
    changes=[]
    for group,title in [("fresh","新题"),("legacy","原任务，含推断风格"),("manual","第一版口语题"),("verified","原任务，仅认可表内风格")]:
        summary=m["groups"][group]
        for key,label in [("base","原模型"),("v1","第一版"),("tuned","第二版")]:
            r=summary[key]
            lines.append(f"| {title} | {label} | {r['hit1']}/{r['n']} | {r['hit5']}/{r['n']}（{r['hit5']/r['n']:.1%}） | {r['mrr10']:.4f} |")
        if group=="verified":
            lines.extend(["",f"仅认可表内风格时，{r['n']-r['covered']} 个任务没有符合标注的候选，仍计入分母。"])
            continue
        ranks=read(group+"-ranks.json")
        for a,b,c in zip(ranks["base"],ranks["v1"],ranks["tuned"],strict=True):
            if len({(x["rank"] or 11)<=5 for x in (a,b,c)})==1:
                continue
            results=" | ".join(str(x["rank"] or "未进前十") for x in (a,b,c))
            changes.append(f"| {a['id']} | {a['query']} | {results} |")
    lines.extend(["","## 新题分组", "", "| 子集 | 原模型首位 | 第二版首位 | 原模型前五 | 第二版前五 |",
                  "|---|---:|---:|---:|---:|"])
    for k,name in [("attribute","直接属性"),("style","风格"),("negative","否定"),("followup","连续补充")]:
        s=m["subgroups"][k]
        entries=[f"{s[model][metric]}/{s[model]['n']}" for metric in ["hit1","hit5"] for model in ["base","tuned"]]
        lines.append("| "+name+" | "+" | ".join(entries)+" |")
    lines.extend(["","## 前五命中有变化的例子","","| 编号 | 用户表达 | 原排名 | 第一版 | 第二版 |",
                  "|---|---|---:|---:|---:|",*changes,"",
                  "## 下一步","","回查排除材料的需求，分开记录意图、用户明确排除的值和候选商品材质。用条件过滤排除不合格候选，再对候选排序。另留新题验证规则，勿反复使用本轮新题挑选参数。",
                  "", "[逐题结果](fresh-ranks.json) · [回归结果](legacy-ranks.json) · [训练过程](epochs.json) · [指标与校验值](metrics.json)"])
    (out/"评测报告.md").write_text("\n".join(lines)+"\n",encoding="utf8")
