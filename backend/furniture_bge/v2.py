"""Run after V1. All experiments use the same catalog and category constraints."""
import argparse
from collections import Counter
from pathlib import Path
import json

import numpy as np

from .catalog import TRAIN, DEV, TEST, describe, save
from .encoder import Features, PREFIX, WEIGHT_HASH, checksum, session, tokenizer, encode, unit
from .lora import embed
from .review import select
from .tasks import measure, holdout, legacy
from .v2_data import generate, fresh
from .v2_fit import fit
from .v2_report import report


def read(path):
    return json.loads(path.read_text("utf-8"))


def validate(assets, train, dev, groups):
    sets = []
    for rows, cats in [(train,TRAIN),(dev,DEV),(sum(groups.values(),[]),TEST)]:
        if not rows or any(not row["pool"] for row in rows):
            raise ValueError("Empty group or category")
        ids = {i for row in rows for i in row["pool"]}
        if not all(assets[i]["category"] in cats for i in ids):
            raise ValueError("Category leakage")
        sets.append(({assets[i]["modelID"] for i in ids},{r["query"] for r in rows}))
    for i, (ids, queries) in enumerate(sets):
        for other, text in sets[:i]:
            if ids & other or queries & text:
                raise ValueError("Overlapping items or queries")


def compare(rows, predictions):
    metrics, traces = {}, {}
    for method,(query, index) in predictions.items():
        metrics[method], traces[method] = measure(rows,[query[r["query"]] for r in rows],index)
    for key,before,after in [("lost",True,False),("gained",False,True)]:
        metrics[key]=[a["id"] for a,b in zip(traces["base"], traces["tuned"],strict=True)
                      if ((a["rank"] or 11)<=5)==before and ((b["rank"] or 11)<=5)==after]
    return metrics,traces


def run(root,model,out):
    if root.resolve()==out.resolve():
        raise ValueError("Keep V1 files separate")
    manifest=read(root/"metrics.json")
    for name in ("catalog.json","base.onnx","base-index.npy","index.npy","furniture.onnx","tokenizer.json"):
        if checksum(root/name)!=manifest["files"][name]:
            raise ValueError(f"V1 artifact changed: {name}")
    if checksum(root/"base.onnx")!=WEIGHT_HASH:
        raise ValueError("Unexpected baseline")
    assets=read(root/"catalog.json")
    train,dev=generate(assets),generate(assets,True)
    groups={"fresh":fresh(assets),"manual":holdout(assets),"legacy":legacy(assets,"styleList"),
            "verified":legacy(assets,"verified_styles")}
    validate(assets,train,dev,groups)
    e=Features(model,out)
    def features(rows):
        return e.get([PREFIX+r["query"] for r in rows])
    texts=[describe(x) for x in assets]
    df=e.get(texts)
    epoch,params,log,count=fit(assets,train,dev,features(train),features(dev),df,e.norm)
    save(out/"epochs.json",log)
    save(out/"train.json",train)
    save(out/"validation.json",dev)
    np.savez(out/"adapter.npz",a=params[0],b=params[1])
    path=e.export(*params)
    save(out/"fit.json",dict(epoch=epoch,descriptions=count,sha=checksum(path)))
    index=unit(encode(session(path),e.tok,texts)[0])
    np.save(out/"index.npy",index)
    evaluate(root,out,e,df,index)


def evaluate(root,out,e,df,index):
    assets=read(root/"catalog.json")
    fitinfo=read(out/"fit.json")
    train,dev=read(out/"train.json"),read(out/"validation.json")
    groups={"fresh":fresh(assets),"manual":holdout(assets),"legacy":legacy(assets,"styleList"),
            "verified":legacy(assets,"verified_styles")}
    validate(assets,train,dev,groups)
    if fitinfo["sha"]!=checksum(out/"furniture.onnx"):
        raise ValueError("V2 weights changed")
    with np.load(out/"adapter.npz") as delta:
        params=delta["a"],delta["b"]
    check=embed(df,e.norm,params)
    np.testing.assert_allclose(check,index,atol=2e-5)
    qs=sorted({r["query"] for group in groups.values() for r in group})
    predictions={}
    new_text=[PREFIX+q for q in qs]
    tok=tokenizer(root)
    for key,weights,matrix in [("base",root/"base.onnx",np.load(root/"base-index.npy")),
                               ("v1",root/"furniture.onnx",np.load(root/"index.npy")),
                               ("tuned",out/"furniture.onnx",index)]:
        qvec=unit(encode(session(weights),tok,new_text)[0])
        predictions[key]=dict(zip(qs,qvec,strict=True)),matrix
    metrics={"fit":fitinfo,"catalog_sha256":checksum(root/"catalog.json"),
             "test_sha256":checksum(Path(__file__).with_name("v2_test.tsv")),
             "index_sha256":checksum(out/"index.npy"),"max_error":float(np.max(abs(check-index))),
             "train_size":len(train),"dev_size":len(dev),"types":dict(Counter(r["kind"] for r in train)),
             "styles":dict(Counter(s for r in train for s in r["tags"] if s.endswith("风"))),
             "groups":{},"subgroups":{}}
    for name,rows in groups.items():
        summary,ranks=compare(rows,predictions)
        save(out/(name+"-targets.json"),rows)
        save(out/(name+"-ranks.json"),ranks)
        metrics["groups"][name]=summary
        print(name,summary,flush=True)
    for kind in sorted({r["kind"] for r in groups["fresh"]}):
        subset=[r for r in groups["fresh"] if r["kind"]==kind]
        metrics["subgroups"][kind]=compare(subset,predictions)[0]
    metrics["selected"]=select(metrics["groups"])
    save(out/"metrics.json",metrics)
    report(out)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True,type=Path,help="V1 artifact directory")
    p.add_argument("--model",required=True,type=Path,help="Original FP32 ONNX model folder")
    p.add_argument("--out",required=True,type=Path,help="Separate V2 directory")
    args=p.parse_args()
    run(args.root,args.model,args.out)
