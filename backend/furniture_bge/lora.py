"""Rank-16 update to BGE layer 11 FFN output. Exact CLS gradients with a frozen prefix."""
import numpy as np

from .tasks import measure


def embed(features, norm, params, backward=False):
    x, z = features
    a, b = params
    u = x @ a
    h = z + u @ b
    h -= h.mean(1, keepdims=True)
    inv = 1 / np.sqrt(np.mean(h*h, axis=1, keepdims=True) + 1e-12)
    y = h * inv
    g, bias = norm
    hidden = y*g + bias
    length = np.linalg.norm(hidden, axis=1, keepdims=True)
    v = hidden / length
    if not backward:
        return v

    def grad(dv):
        dy = (dv - v*(dv*v).sum(1, keepdims=True)) * g / length
        dh = inv * (dy - dy.mean(1, keepdims=True) - y*(y*dy).mean(1, keepdims=True))
        return x.T @ (dh @ b.T), u.T @ dh
    return v, grad


def mine(rows, q, d):
    batches = []
    for row, query in zip(rows, q, strict=True):
        pool = row["pool"]
        positive = set(row["positive"])
        hard = [pool[i] for i in np.argsort(-(d[pool] @ query), kind="stable") if pool[i] not in positive]
        if not positive or len(hard) < 5:
            raise ValueError("Need one positive and five negatives")
        # Rotate over all valid positives. No other positive can be an in-batch negative.
        batches.append(hard[:5])
    return np.array(batches)


def loss_grad(qf, df, norm, params, ids, temperature=.04):
    q, back_q = embed(qf, norm, params, True)
    uniq, inv = np.unique(ids.ravel(), return_inverse=True)
    docs, back_d = embed(tuple(x[uniq] for x in df), norm, params, True)
    inv = inv.reshape(ids.shape)
    selected = docs[inv]
    logits = np.einsum("ij,ikj->ik", q, selected) / temperature
    logits -= logits.max(1, keepdims=True)
    exp = np.exp(logits)
    prob = exp / exp.sum(1, keepdims=True)
    loss = -np.log(prob[:, 0]).mean()
    prob[:, 0] -= 1
    prob /= temperature * len(ids)
    dq = np.einsum("ik,ikj->ij", prob, selected)
    dd = np.zeros_like(docs)
    np.add.at(dd, inv, prob[:, :, None] * q[:, None, :])
    return loss, [x+y for x, y in zip(back_q(dq), back_d(dd))]


def fit(train, dev, tf, vf, df, norm, seed=42, epochs=12, rank=16, lr=.002):
    rng = np.random.default_rng(seed)
    params = [rng.normal(0, .015, (df[0].shape[1], rank)).astype("f"),
              np.zeros((rank, df[1].shape[1]), "f")]
    neg = mine(train, embed(tf, norm, params), embed(df, norm, params))
    m, v = [[np.zeros_like(p) for p in params] for _ in range(2)]
    steps = 0
    log = []
    best = None
    for epoch in range(epochs+1):
        losses = []
        if epoch:
            order = rng.permutation(len(train))
            for start in range(0, len(order), 24):
                idx = order[start:start+24]
                pos = [rng.choice(train[i]["positive"]) for i in idx]
                ids = np.column_stack((pos, neg[idx]))
                loss, grads = loss_grad(tuple(t[idx] for t in tf), df, norm, params, ids)
                if not np.isfinite(loss):
                    raise ArithmeticError("Training diverged")
                losses.append(float(loss))
                steps += 1
                for j, grad in enumerate(grads):
                    m[j] = .9*m[j]+.1*grad
                    v[j] = .999*v[j]+.001*grad**2
                    params[j] -= lr*(m[j]/(1-.9**steps))/(np.sqrt(v[j]/(1-.999**steps))+1e-8)
        metrics, _ = measure(dev, embed(vf, norm, params), embed(df, norm, params))
        log.append(dict(epoch=epoch, loss=float(np.mean(losses)) if losses else None, **metrics))
        print(log[-1], flush=True)
        if epoch and (best is None or metrics["mrr10"] > log[best[0]]["mrr10"]):
            best = epoch, [p.copy() for p in params]
    return best, log, neg
