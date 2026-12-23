import unittest

import numpy as np

from .catalog import FIELDS
from .v2 import compare
from .v2_data import fresh, matches
from .v2_fit import masks, objective


class V2Tests(unittest.TestCase):
    def test_negations(self):
        self.assertTrue(matches(["Wood", "!Fabric"], {"Wood"}))
        self.assertFalse(matches(["Wood","!Fabric"], {"Wood","Fabric"}))
        self.assertFalse(matches(["Wood","!Fabric"], {"Metal"}))

    def test_frozen(self):
        rows=fresh([])
        self.assertEqual(len(set(r["query"] for r in rows)),40)
        for kind in ("negative","followup","attribute","style"):
            self.assertEqual(sum(r["kind"]==kind for r in rows),10)

    def test_duplicate(self):
        a=dict(category="desk",styleList=["原木风"],**dict.fromkeys(FIELDS,"Wood"))
        b=dict(a,styleList=["侘寂风"])
        rows=[dict(pool=[0,1,2],positive=[0,1])]
        keys,valid,positive=masks(rows,[a,a,b])
        self.assertEqual(keys,[0,2])
        self.assertEqual(positive.tolist(),[[True,False]])
        self.assertEqual(valid.tolist(),[[True,True]])
        rows[0]["positive"]=[1]
        with self.assertRaises(ValueError):
            masks(rows,[a,a,b])

    def test_multi_positive_gradient(self):
        rng=np.random.default_rng(12)
        q,d,q0,d0=[rng.normal(size=(n,6)) for n in (2,4,2,4)]
        valid=np.array([[1,1,1,0],[0,1,1,1]],bool)
        pos=np.array([[1,0,1,0],[0,0,0,1]],bool)
        def f():
            return objective(q,d,q0,d0,valid,pos,temp=.4,anchor=1.2)
        for x,grad in zip([q,d],f()[1:]):
            for ix in np.ndindex(x.shape):
                base=x[ix]
                x[ix]=base+1e-5
                up=f()[0]
                x[ix]=base-1e-5
                down=f()[0]
                x[ix]=base
                self.assertAlmostEqual(grad[ix],(up-down)/2e-5,places=6)

    def test_report_lost_even_if_other_queries_improve(self):
        pairs=[dict(query=k,id=k,pool=list(range(6)),positive=[0]) for k in ("a","b")]
        queries={"a":np.ones(1),"b":-np.ones(1)}
        base=np.arange(6)[:,None]
        summary,_=compare(pairs,dict(base=(queries,base),tuned=(queries,-base)))
        self.assertEqual(summary["lost"],["b"])
        self.assertEqual(summary["gained"],["a"])
