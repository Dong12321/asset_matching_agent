"""Train and check a single BGE adapter without a GPU or a model API."""
import argparse
from pathlib import Path
import json
import shutil

import numpy as np

from .catalog import prepare, save, describe, TEST, TRAIN, DEV
from .encoder import Features, PREFIX, checksum, session, tokenizer, encode, unit, WEIGHT_HASH
from .lora import fit, embed
from .review import select, report
from .practice import check
from .tasks import synthetic, holdout, legacy, measure


def search(out, category, text, candidate=False, practice=False):
    data = json.loads((out/"catalog.json").read_text("utf-8"))
    run = json.loads((out/"metrics.json").read_text("utf-8"))
    for name, digest in run["files"].items():
        if checksum(out/name) != digest:
            raise ValueError(f"File changed since indexing: {name}")
    chosen = "tuned" if candidate else run["selected"]
    weights, index_file = ("furniture.onnx", "index.npy") if chosen == "tuned" else ("base.onnx","base-index.npy")
    engine = session(out/weights)
    tok = tokenizer(out)
    print("模型", chosen, "候选库", "练习" if practice else "归档")
    q = unit(encode(engine, tok, [PREFIX+text])[0])[0]
    if practice:
        data = json.loads((out/"practice/assets.json").read_text("utf-8"))
        index = unit(encode(engine,tok,[describe(a) for a in data])[0])
    else:
        index = np.load(out/index_file, allow_pickle=False)
    pool = [i for i, a in enumerate(data) if a["category"] == category]
    if not pool:
        raise ValueError("No assets in this category")
    scores = index[pool] @ q
    for pos in np.argsort(-scores, kind="stable")[:5]:
        a = data[pool[pos]]
        if practice:
            print(a["modelName"], a["file"], describe(a))
            continue
        print(a["modelName"], round(float(scores[pos]), 4), "表内", a["verified_styles"],
              "待核", a["style_suggestions"], describe(a))


def run(args):
    out = args.out
    assets = prepare(args.materials, out, args.install_metadata)
    e = Features(args.model, out)
    texts = [describe(a) for a in assets]
    df = e.get(texts)
    train, dev = synthetic(assets, "train"), synthetic(assets, "dev")
    if TRAIN & TEST or DEV & TEST or TRAIN & DEV:
        raise ValueError("Category overlap")
    def queries(rows):
        return e.get([PREFIX+r["query"] for r in rows])
    tf, vf = queries(train), queries(dev)
    (epoch, params), log, neg = fit(train, dev, tf, vf, df, e.norm)
    for r, negative in zip(train, neg.tolist()):
        r["negatives"] = negative
    save(out/"train.json", train)
    save(out/"validation.json", dev)
    save(out/"epochs.json", log)
    np.savez(out/"adapter.npz", a=params[0], b=params[1])
    model = e.export(*params)
    shutil.copyfile(args.model/"tokenizer.json", out/"tokenizer.json")
    zeros = [params[0], np.zeros_like(params[1])]
    baseline, tuned = (embed(df, e.norm, p) for p in (zeros, params))
    # Run the actual exported model on the full index, not just the training approximation.
    exported = session(model)
    rebuilt = unit(encode(exported, e.tok, texts)[0])
    error = float(np.max(abs(rebuilt-tuned)))
    if not np.isfinite(error) or error > 2e-5:
        raise ValueError(f"ONNX mismatch {error}")
    np.save(out/"index.npy", rebuilt)
    stats = dict(base=WEIGHT_HASH, seed=42, rank=16, epoch=epoch, train=len(train), dev=len(dev),
                 max_export_error=error, groups={})
    manual = holdout(assets)
    groups = {"manual":manual, "legacy":legacy(assets,"styleList"),
              "verified":legacy(assets,"verified_styles")}
    tests = {r["query"] for group in groups.values() for r in group}
    assert not tests.intersection(r["query"] for r in train+dev)
    all_queries = sorted(tests)
    q_export = unit(encode(exported, e.tok, [PREFIX+t for t in all_queries])[0])
    q_ref = embed(e.get([PREFIX+t for t in all_queries]), e.norm, params)
    np.testing.assert_allclose(q_ref, q_export, atol=2e-5)
    qmap = dict(zip(all_queries, q_export))
    for name, rows in groups.items():
        save(out/(name+"-targets.json"), rows)
        results = {}
        ranked = {}
        for method, q, d in [("base", embed(queries(rows), e.norm, zeros), baseline),
                             ("tuned", [qmap[r["query"]] for r in rows], rebuilt)]:
            results[method], ranked[method] = measure(rows, q, d)
        for change, before, after in [("gained",False,True),("lost",True,False)]:
            results[change] = [a["id"] for a,b in zip(ranked["base"],ranked["tuned"])
                               if ((a["rank"] or 99)<=5)==before and ((b["rank"] or 99)<=5)==after]
        save(out/(name+"-ranks.json"), ranked)
        stats["groups"][name] = results
        print(name, results, flush=True)
    stats["selected"] = select(stats["groups"])
    shutil.copyfile(e.model, out/"base.onnx")
    np.save(out/"base-index.npy", baseline)
    check(out)
    stats["files"] = {name:checksum(out/name) for name in
                      ("catalog.json","furniture.onnx","index.npy","tokenizer.json","adapter.npz",
                       "base.onnx","base-index.npy","practice/assets.json")}
    save(out/"metrics.json", stats)
    report(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", type=Path)
    p.add_argument("--materials", type=Path)
    p.add_argument("--install-metadata", action="store_true")
    p.add_argument("--candidate", action="store_true")
    p.add_argument("--practice", action="store_true")
    p.add_argument("--search", nargs=2, metavar=("CATEGORY", "QUERY"))
    args = p.parse_args()
    if args.search:
        search(args.out, *args.search, candidate=args.candidate, practice=args.practice)
    elif not args.model or not args.materials:
        p.error("training needs --model and --materials")
    else:
        run(args)


if __name__ == "__main__":
    main()
