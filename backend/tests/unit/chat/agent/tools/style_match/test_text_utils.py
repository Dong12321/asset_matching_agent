"""text_utils 单测: tags→text."""
from __future__ import annotations

from app.chat.agent.tools.style_match.shared.text_utils import tags_to_text


class TestTagsToText:
    def test_从payload取常用字段(self):
        payload = {
            "Hue_category_dominant": "Beige_Taupe",
            "Mat_dominant": "Linen",
            "Tone_Level": "Light_Warm",
            "styleList": "['奶油风']",
        }
        out = tags_to_text(payload)
        assert "Beige_Taupe" in out
        assert "Linen" in out
        assert "Light_Warm" in out

    def test_空payload_返无(self):
        # tags_to_text 对空 dict 返 "无" (中文 "none")
        assert tags_to_text({}) == "无"
        assert tags_to_text(None) == "无"
