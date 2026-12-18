from __future__ import annotations

from typing import Any, Dict, List

# 不回写到平台的字段（仅用于本地向量库）
_EXCLUDED_PARAMS = {"Dense_Caption", "Category_Sub"}


def flatten_annotation(annotation: Dict[str, Any]) -> List[Dict[str, str]]:
    """将层级化的打标结果转换为扁平 cutomizedParamList 格式

    输入: {
        "Asset_Class": "Soft_Furniture",
        "Global_Attributes": {
            "Color_Pattern": {"Tone_Level": "Light_Warm"}
        }
    }
    输出: [
        {"paramName": "Asset_Class", "paramValue": "Soft_Furniture"},
        {"paramName": "Tone_Level", "paramValue": "Light_Warm"}
    ]
    """
    result: List[Dict[str, str]] = []

    def _flatten(obj: Any) -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, (dict, list)):
                    _flatten(value)
                else:
                    if key in _EXCLUDED_PARAMS:
                        return
                    result.append({
                        "paramName": key,
                        "paramValue": str(value) if value is not None else "",
                    })
        elif isinstance(obj, list):
            for item in obj:
                _flatten(item)

    _flatten(annotation)
    return result
