"""Train against the entire same-category pool, suppress duplicate labels, anchor to base."""
import numpy as np

from .catalog import describe
from .lora import embed
from .tasks import measure


def masks(rows, assets):
    # Equal texts get a single vote. Guard against incompatible labels for identical inputs.
    ids = sorted({i for r in rows for i in r["pool"]})
    representatives = {}
    for i in ids:
        representatives.setdefault(describe(assets[i]), i)
    keys = list(representatives.values())
    column = {describe(assets[i]): j for j, i in enumerate(keys)}
    allowed = np.zeros((len(rows), len(keys)), bool)
    positive = np.zeros_like(allowed)
    for j,r in enumerate(rows):
        yes = set(r["positive"])
        for i in r["pool"]:
            k = column[describe(assets[i])]
            if allowed[j,k] and positive[j,k] != (i in yes):
                raise ValueError("Conflicting labels for identical features")
            allowed[j,k] = True
            positive[j,k] = i in yes
    if not positive.any(1).all() or not (allowed & ~positive).any(1).all():
        raise ValueError("Missing positive or negative")
    return keys, allowed, positive


def masked_softmax(logits, valid):
    x = np.where(valid, logits, -np.inf)
    hi = x.max(1, keepdims=True)
    e = np.exp(x-hi)
    total = e.sum(1, keepdims=True)
    return e/total, hi+np.log(total)


def objective(q, d, q0, d0, valid, pos, temp=.032, anchor=4.):
    # Negative log probability of any valid positive, with a penalty for representation drift.
    scores = (q @ d.T)/temp
    full, lf = masked_softmax(scores, valid)
    target, lp = masked_softmax(scores, pos)
    ds = (full-target)/(len(q)*temp)
    dq = ds @ d
    dd = ds.T @ q
    loss = np.mean(lf-lp)
    for vec,base,grad in [(q,q0,dq),(d,d0,dd)]:
        loss += anchor * np.sum((vec-base)**2)/(2*len(vec))
        grad += anchor * (vec-base)/len(vec)
    return float(loss), dq, dd


def fit(assets, train, dev, tf, vf, df, norm, rank=16, epochs=10, lr=.00045, seed=42):
    rng = np.random.default_rng(seed)
    params = [rng.normal(0,.015,(df[0].shape[1],rank)).astype("f"),
              np.zeros((rank,df[1].shape[1]),"f")]
    keys,valid,positive = masks(train,assets)
    docs = tuple(x[keys] for x in df)
    q0 = embed(tf,norm,params)
    d0 = embed(docs,norm,params)
    moments,variances = [[np.zeros_like(p) for p in params] for _ in range(2)]
    log = []
    steps = 0
    best = None
    for epoch in range(epochs+1):
        losses = []
        if epoch:
            order = rng.permutation(len(train))
            for start in range(0,len(order),64):
                idx=order[start:start+64]
                q,bq = embed(tuple(x[idx] for x in tf), norm, params, True)
                d,bd = embed(docs,norm,params,True)
                loss,dq,dd = objective(q,d,q0[idx],d0,valid[idx],positive[idx])
                if not np.isfinite(loss):
                    raise ValueError("Nonfinite loss")
                losses.append(loss)
                steps += 1
                for j,(g1,g2) in enumerate(zip(bq(dq),bd(dd))):
                    grad=g1+g2
                    moments[j]=.9*moments[j]+.1*grad
                    variances[j]=.999*variances[j]+.001*grad**2
                    params[j]-=lr*(moments[j]/(1-.9**steps))/(np.sqrt(variances[j]/(1-.999**steps))+1e-8)
        stats,_ = measure(dev,embed(vf,norm,params),embed(df,norm,params))
        log.append(dict(epoch=epoch,loss=float(np.mean(losses)) if losses else None,**stats))
        print(log[-1],flush=True)
        # Select a nonzero challenger by validation only. The release gate is independent.
        score = stats["hit5"]/stats["n"] + stats["mrr10"]
        if epoch and (best is None or score>best[0]):
            best = score,epoch,[p.copy() for p in params]
    return best[1],best[2],log,len(keys)
