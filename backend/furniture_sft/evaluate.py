"""Score free-running predictions. Never use all-positive legacy prompts as accuracy evidence."""
import ast
import json
from pathlib import Path
import re
import sys
from .schema import parse,project_cases
from .data import splits


def rules():
    # Load just the existing pure rule, without importing the database or network clients.
    file=Path(__file__).parents[1]/"app/local_demo.py"
    tree=ast.parse(file.read_text("utf8"))
    tree.body=[n for n in tree.body if
               (isinstance(n,ast.FunctionDef) and n.name=="route_text") or
               (isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=="_ROOMS")]
    ns={"re":re}
    exec(compile(tree,str(file),"exec"),ns)
    return ns["route_text"]


def intents(expected, predicted):
    pairs=list(zip(expected,predicted,strict=True))
    macro=[]
    for label in ["style_match","query","chat"]:
        tp=sum(a==label and b==label for a,b in pairs)
        denominator=expected.count(label)+predicted.count(label)
        macro.append(2*tp/denominator if denominator else 0)
    return dict(n=len(pairs),correct=sum(a==b for a,b in pairs),macro_f1=round(sum(macro)/3,4),
                no_edit=expected.count("query")+expected.count("chat"),
                false_edit=sum(a!="style_match" and b=="style_match" for a,b in pairs),
                missed_edit=sum(a=="style_match" and b!="style_match" for a,b in pairs))


def score(test, actual):
    pairs=list(zip(test,actual,strict=True))
    result=intents([parse(x.code)["intent"] for x in test],[parse(p)["intent"] for p in actual])
    result["exact"]=sum(x.code==p for x,p in pairs)
    result["followup_exact"]=sum(x.code==p for x,p in pairs if x.history)
    result["followup_n"]=sum(bool(x.history) for x in test)
    for i,key in enumerate(["action","room","category","excluded_material"]):
        result[key]=sum(x.code[i]==p[i] for x,p in pairs)
        result[key+"_present"]=sum(x.code[i]!="无" for x,p in pairs)
        result[key+"_present_correct"]=sum(x.code[i]==p[i]!="无" for x,p in pairs)
    return result


def evaluate(root):
    def read(name):
        return json.loads((root/(name+".json")).read_text("utf8"))
    train,dev,test=splits()
    run=read("run")
    legacy=project_cases()
    n=len(test)
    predicted={k:read(k) for k in ("baseline","tuned")}
    if any(len(rows)!=n+len(legacy) for rows in predicted.values()):
        raise ValueError("Unaligned test rows")
    data=read("datasets")
    if any([vars(r) for r in rows]!=data[k] for rows,k in [(train,"train"),(dev,"validation"),(test,"test")]):
        raise ValueError("Dataset differs from run")
    fallback=rules()
    rule_pred=[fallback(t.text)["intent"] for t in test]
    scores={"rules":intents([parse(x.code)["intent"] for x in test],rule_pred)}
    scores["rules"]["legacy_edit"]=sum(fallback(t)["intent"]=="style_match" for _,_,t in legacy)
    for method,all_codes in predicted.items():
        s=score(test,all_codes[:n])
        s["legacy_edit"]=sum(code[0]=="改" for code in all_codes[n:])
        scores[method]=s
    rows=[dict(id=i+1,**vars(t),expected=parse(t.code),rules=rule_pred[i],
               **{m:parse(codes[i]) for m,codes in predicted.items()}) for i,t in enumerate(test)]
    archive=[dict(id=key,history=h,text=t,**{m:parse(codes[n+i]) for m,codes in predicted.items()})
             for i,(key,h,t) in enumerate(legacy)]
    for name,content in [("metrics",scores),("details",rows),("legacy",archive)]:
        (root/(name+".json")).write_text(json.dumps(content,ensure_ascii=False,indent=1),encoding="utf8")
    lines=["# 家具助手意图识别与参数提取", "",
           "本地实验只输出建议，不执行场景修改。对比对象为原有本地规则和相同提示、相同解码约束下的 Qwen2.5-0.5B-Instruct 微调前后。没有调用在线路由。", "",
           f"训练 {len(train)} 条，验证 {len(dev)} 条，新编测试 {n} 条。按验证集交叉熵选择第 {run['epoch']} 轮。LoRA 更新末层 MLP 输出矩阵，共 {run['params']:,} 个参数。历史与当前消息作为输入，四个单字标签和结束符参与自回归监督。测试逐项生成，未提供标准答案前缀。",
           "", "| 方法 | 三类意图 | 宏平均 F1 | 七类操作 | 四项全对 | 错把非修改当修改 | 项目修改请求召回 |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for key,title in [("rules","原有离线规则"),("baseline","基础模型"),("tuned","微调后")]:
        s=scores[key]
        def frac(k):
            return f"{s[k]}/{n}" if k in s else "—"
        lines.append(f"| {title} | {frac('correct')} | {s['macro_f1']:.4f} | {frac('action')} | {frac('exact')} | {s['false_edit']}/{s['no_edit']} | {s['legacy_edit']}/{len(legacy)} |")
    lines.extend(["","三类意图为修改、查询和闲聊。七类操作把查询分成查家具、渲染、进度、列房间、识别既有图片。四项全对还要求房间类型、家具品类和排除材质正确。原有规则只接收当前句，无结构化参数对照。最后一列全是修改请求，不能当作综合准确率。", "",
                  "| 微调后的字段 | 含空值 | 仅有明确条件 |","|---|---:|---:|"])
    s=scores["tuned"]
    for key,label in [("room","房间"),("category","品类"),("excluded_material","排除材质")]:
        lines.append(f"| {label} | {s[key]}/{n} | {s[key+'_present_correct']}/{s[key+'_present']} |")
    lines.extend(["",f"有上文的测试中 {s['followup_exact']}/{s['followup_n']} 四项全对。测试为人工构造的离线问题，不代表线上分布。多目标只标记为多，不列出所有对象。不支持的材质及复合条件须交给后续流程。", "",
                  "## 未通过的例子","","按操作、房间、家具、排除材质的顺序列出。", "",
                  "| 上文 | 当前句 | 预期 | 预测 |","|---|---|---|---|"])
    for x,p in zip(test,predicted["tuned"][:n]):
        if x.code!=p:
            lines.append(f"| {x.history or '—'} | {x.text} | {x.code} | {p} |")
    lines.extend(["","[结构化明细](details.json) · [旧题](legacy.json) · [训练记录](epochs.json) · [数据集](datasets.json)"])
    (root/"评测报告.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    print(scores,flush=True)


if __name__=="__main__":
    evaluate(Path(sys.argv[1]))
