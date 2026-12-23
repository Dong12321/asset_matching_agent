"""Run with python -m unittest furniture_bge.test_pipeline from backend."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from app.archive_overlay import enrich_archived, read_enrichment
from .catalog import TRAIN, DEV, TEST, resolve
from .lora import loss_grad, mine
from .practice import generate
from .review import select
from .tasks import holdout, measure


class PipelineTests(unittest.TestCase):
    def test_split(self):
        self.assertEqual(len(holdout([])), 36)
        self.assertFalse(TRAIN & DEV or TRAIN & TEST or DEV & TEST)

    def test_ambiguous_rows(self):
        a = dict(modelID="x", category="desk", styleList="北欧风",
                 Mat_category_dominant="Wood", Hue_category_dominant="Brown",
                 Dense_Caption="natural wood desk")
        rec = resolve([(1,("奶油风",),(1,2,3)), (2,("奶油风",),(1,2,4))], a)
        self.assertTrue(rec["conflict"])
        self.assertFalse(rec["size"])
        result = enrich_archived(a,rec)
        self.assertEqual(result["styleList"], ["奶油风"])
        self.assertIn("原木风",result["style_suggestions"])
        self.assertFalse(result["style_inferred"])
        self.assertEqual(a["styleList"],"北欧风")
        self.assertEqual(result["modelID"],"x")

    def test_ignore_wrong_archive(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            (root/"meta").write_text('{"schema":1,"archive_sha256":"stale","records":{"x":1}}')
            (root/"archive").write_bytes(b"new")
            self.assertEqual(read_enrichment(root/"archive",root/"meta"),{})

    def test_metrics(self):
        rows=[dict(id=i,query="",pool=list(range(11)),positive=[i]) for i in (0,1,4,5,10)]
        s,_=measure(rows,np.ones((5,1)),np.arange(11,0,-1)[:,None])
        self.assertEqual(s["hit5"],3)
        self.assertAlmostEqual(s["mrr10"],(1+.5+.2+1/6)/5,places=6)

    def test_hard_negative_excludes_all_correct(self):
        neg=mine([dict(pool=list(range(7)),positive=[1,6])],np.ones((1,1)),np.arange(7)[:,None])
        self.assertEqual(neg.tolist(),[[5,4,3,2,0]])

    def test_gradient_both_towers(self):
        random=np.random.default_rng(5).standard_normal
        q=(random((3,7)),random((3,4)))
        d=(random((5,7)),random((5,4)))
        params=(random((7,2)),random((2,4)))
        norm=(random(4),random(4))
        # Repeated negatives exercise the scatter-add of document gradients.
        idx=np.array([[0,1,2],[1,2,3],[4,2,0]])
        def loss():
            return loss_grad(q,d,norm,params,idx,temperature=.3)
        _,grads=loss()
        for p,g in zip(params,grads):
            for ix in np.ndindex(p.shape):
                orig=p[ix]
                p[ix]=orig+1e-5
                hi=loss()[0]
                p[ix]=orig-1e-5
                lo=loss()[0]
                p[ix]=orig
                self.assertAlmostEqual(g[ix],(hi-lo)/2e-5,places=6)

    def test_block_regression(self):
        sample=dict(base=dict(mrr10=.8,hit5=10),tuned=dict(mrr10=.85,hit5=11),lost=["one"])
        self.assertEqual(select({"demo":sample}),"base")
        sample["lost"]=[]
        self.assertEqual(select({"demo":sample}),"tuned")

    def test_mesh_integrity(self):
        with TemporaryDirectory() as td:
            assets=generate(Path(td))
            self.assertEqual(len(set(a["modelID"] for a in assets)),16)
            for a in assets:
                path=Path(td)/"practice"/a["file"]
                lines=path.read_text().splitlines()
                n=sum(l.startswith("v ") for l in lines)
                self.assertTrue(path.with_suffix(".mtl").exists())
                self.assertGreater(n,0)
                for line in lines:
                    if line.startswith("f "):
                        ids=[int(v) for v in line.split()[1:]]
                        self.assertEqual(len(set(ids)),len(ids))
                        self.assertTrue(min(ids)>=1 and max(ids)<=n)
