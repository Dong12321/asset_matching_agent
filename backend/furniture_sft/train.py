"""Teacher-forced SFT with exact 151936-token CE on assistant response positions."""
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

import torch
import torch.nn.functional as F
from safetensors.torch import load_file,save_file

from .data import splits
from .model import Qwen,sha,HASHES
from .schema import Example, project_cases


def save(file, data):
    tmp=file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding="utf8")
    tmp.replace(file)


def loss(net, cache, idx, a, b):
    x,h,y=[cache[k][idx].flatten(0,1) for k in ("x","h","y")]
    hidden=net.net.norm(h+(x@a)@b)
    logits=F.linear(hidden,net.head)
    return F.cross_entropy(logits,y)


def train(net,train_set,dev_set,root,rank=32,epochs=8,seed=42):
    torch.manual_seed(seed)
    a=torch.nn.Parameter(torch.randn(net.target.in_features,rank)*.01)
    b=torch.nn.Parameter(torch.zeros(rank,net.target.out_features))
    opt=torch.optim.AdamW([a,b],lr=.0025,weight_decay=.01)
    best=float("inf")
    log=[]
    start=time.perf_counter()
    for epoch in range(epochs+1):
        losses=[]
        if epoch:
            for idx in torch.randperm(len(train_set["y"])).split(24):
                opt.zero_grad(set_to_none=True)
                ce=loss(net,train_set,idx,a,b)
                ce.backward()
                torch.nn.utils.clip_grad_norm_([a,b],1.,error_if_nonfinite=True)
                opt.step()
                losses.extend([ce.item()]*len(idx))
        with torch.no_grad():
            val=loss(net,dev_set,slice(None),a,b).item()
        row=dict(epoch=epoch,train_loss=sum(losses)/len(losses) if losses else None,
                 val_loss=val,elapsed_s=round(time.perf_counter()-start,2))
        log.append(row)
        if epoch and val<best:
            best=val
            save_file({"A":a.detach(),"B":b.detach()},root/"adapter.safetensors",
                      metadata={"target":"model.layers.23.mlp.down_proj","rank":str(rank),
                                "scale":"1","epoch":str(epoch),"base":HASHES["model.safetensors"]})
        save(root/"epochs.json",log)
        print(row,flush=True)
    return min(log[1:],key=lambda row:row["val_loss"])["epoch"]


def main(root):
    train_rows,dev,test=splits()
    reg=[Example(text,"改无无无",hist) for _,hist,text in project_cases()]
    samples=test+reg
    save(root/"datasets.json", {k:[asdict(row) for row in rows] for k,rows in
                                [("train",train_rows),("validation",dev),("test",test)]})
    net=Qwen(root/"model")
    # Same input and four-slot constrained decoding for the unmodified base.
    baseline=net.generate(samples)
    save(root/"baseline.json",baseline)
    print("Baseline ready",len(baseline),Counter(x[0] for x in baseline),flush=True)
    epoch=train(net,net.features(train_rows,root),net.features(dev,root),root)
    delta=load_file(root/"adapter.safetensors")
    tuned=net.generate(samples,delta)
    save(root/"tuned.json",tuned)
    save(root/"run.json",dict(epoch=epoch,train=len(train_rows),validation=len(dev),
                             test=len(test),regression=len(reg),hashes=HASHES,
                             adapter_sha=sha(root/"adapter.safetensors"),
                             params=sum(x.numel() for x in delta.values())))
    from .evaluate import evaluate
    evaluate(root)


if __name__=="__main__":
    main(Path(sys.argv[1]))
