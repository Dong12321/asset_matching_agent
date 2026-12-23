"""Offline data, scoring and safety boundary tests."""
import unittest
from .data import splits
from .schema import Example,parse,project_cases
from .evaluate import score,rules


class Tests(unittest.TestCase):
    def test_partition(self):
        train,dev,test=splits()
        self.assertEqual([len(train),len(dev),len(test)],[587,32,60])
        self.assertEqual(len(project_cases()),27)
        self.assertEqual({x.code[0] for x in test},set("改查渲状房图聊"))

    def test_codes(self):
        s=parse("改客沙皮")
        self.assertEqual(s,dict(intent="style_match",query_type=None,room="客厅",
                                category="sofa",excluded_material="Leather"))
        self.assertEqual(parse("渲卧无无")["query_type"],"render")
        self.assertEqual(parse("查客沙无")["query_type"],"assets")
        for bad in ("改客","改客沙电","查客桌空","改客沙皮木",""):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_no_gold_in_prompt(self):
        self.assertEqual(Example("用户原话","查客沙无","上文").prompt(),
                         Example("用户原话","改餐桌石","上文").prompt())

    def test_counts(self):
        rows=[Example("甲","查客沙无"), Example("乙","改客沙皮","历史"),
              Example("丙","聊无无无"),Example("丁","渲客无无")]
        s=score(rows,["改客沙无","改客沙无","聊无无无","图客无无"])
        self.assertEqual((s["correct"],s["action"],s["exact"]),(3,2,1))
        self.assertEqual((s["false_edit"],s["no_edit"],s["missed_edit"]),(1,3,0))
        self.assertEqual((s["followup_n"],s["followup_exact"]),(1,0))
        self.assertEqual(s["excluded_material_present_correct"],0)

    def test_fallback(self):
        self.assertEqual(rules()("把客厅沙发换成绿色")["intent"],"style_match")
        self.assertEqual(rules()("渲染客厅")["query_type"],"render")
