from __future__ import annotations

import base64
import io
import json
import re
import time
import threading
from typing import Any, Dict, List, Optional

import httpx
from PIL import Image

from app.config import settings

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_semaphore = threading.BoundedSemaphore(max(1, settings.MODEL_API_MAX_CONCURRENCY))


class AnnotationEngine:
    """标注引擎：调用 VL 模型生成结构化标签与稠密描述"""

    def annotate_image_url(self, image_url: str) -> Dict[str, Any]:
        """从 URL 下载图片并打标"""
        image_base64 = self._download_image(image_url)
        if not image_base64:
            return {}
        return self._call_vl_model(image_base64)

    def annotate_image_base64(self, image_base64: str, *, category_hint: str = "") -> Dict[str, Any]:
        """直接用 base64 图片打标"""
        return self._call_vl_model(image_base64, category_hint=category_hint)

    def _download_image(self, url: str, timeout: int = 30) -> Optional[str]:
        """下载图片并转为 base64"""
        try:
            with _semaphore:
                resp = httpx.get(url, timeout=timeout, follow_redirects=True)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content))
            # 去除 alpha 通道（RGBA/P 无法保存为 JPEG）
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            # 压缩：最大 1024px，JPEG 质量 85
            img.thumbnail((1024, 1024), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            return base64.b64encode(buf.getvalue()).decode("utf-8")
        except Exception as e:
            print(f"[AnnotationEngine] 图片下载失败: {url}, 错误: {e}")
            return None

    def _call_vl_model(self, image_base64: str, *, category_hint: str = "") -> Dict[str, Any]:
        api_key = settings.VL_API_KEY
        base_url = settings.VL_BASE_URL
        model = settings.VL_MODEL
        api_url = f"{base_url}/chat/completions"

        prompt = self._build_composite_prompt()
        if category_hint:
            prompt += (
                f"\n已核对的商品分类：{category_hint}。以商品为主体；不要把背景、分区示意色"
                "和辅助物体当成商品颜色。材质、颜色和二维外轮廓看不清时留空，"
                "不要从单张图片猜测尺寸、三维结构或款式商品编号。"
            )

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }

        data = self._post_model_json(api_url, payload, api_key)
        content = data["choices"][0]["message"]["content"]
        return self._parse_json_response(content)

    def _post_model_json(self, api_url: str, payload: Dict[str, Any], api_key: str) -> Dict[str, Any]:
        retries = settings.MODEL_API_RETRIES
        timeout = settings.MODEL_API_TIMEOUT
        base_delay = settings.MODEL_API_RETRY_BASE_DELAY

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                with _semaphore:
                    resp = httpx.post(api_url, headers=headers, json=payload, timeout=timeout)
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                last_error = exc
                if status_code not in RETRYABLE_STATUS_CODES or attempt >= retries:
                    raise
            except httpx.RequestException as exc:
                last_error = exc
                if attempt >= retries:
                    raise

            time.sleep(base_delay * attempt)

        if last_error is not None:
            raise last_error
        raise RuntimeError("Model API request failed")

    def _parse_json_response(self, response_text: str) -> Dict[str, Any]:
        if not response_text:
            return {}
        text = response_text.strip()
        text = text.replace("```json", "").replace("```", "")
        text = text.lstrip("\ufeff")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"(\{[\s\S]*\})", text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1))
                except json.JSONDecodeError:
                    pass
            raise ValueError(f"无法解析模型返回的JSON: {text[:200]}")

    def _build_composite_prompt(self) -> str:
        return """## 任务概述
你是一位顶级的家居资产数字化专家兼空间美学文案大师。请仔细观察提供的图片，完成以下任务：
1. **资产分类 (Asset Classification)**：首先判断该图片属于四大类中的哪一类（软装、柜体、点缀、硬装）。
2. **结构化打标 (Structured Tagging)**：提取全局共性特征（色彩/材质），并根据资产类别，提取专属的物理形态特征。
3. **稠密描述 (Dense_Caption)**：运用"孤立镜像描述法"，结合所属类别的特殊美学方法论，生成一段饱含情绪与空间氛围的自然语言描述。

## 第一部分：全局共性标签 (Global_Attributes) - 所有资产必填

### 1. Color_Pattern (色彩基调)
- **Tone_Level (明暗冷暖色调)**: Light_Warm / Dark_Warm / Light_Cool / Dark_Cool / Neutral
- **Hue_category_dominant / Hue_category_accent**: White_Cream / Beige_Taupe / Brown / Grey / Blue / Green / Yellow_Orange / Pink_Purple / Red_Burgundy / Black / Metallic / Transparent / Neutral / White
- **Hue_dominant / Hue_accent**: 见 Hue_category 对应细分值
- **Surface_Pattern**: Solid / Texture_Only / Geometric / Organic / Fluted / Striped / Checkered / Marbled / Gradient / Mixed / Repetitive_Grid

### 2. Material_Tactility (材质肌理)
- **Mat_category_dominant**: Wood / Metal / Stone / Glass_Acrylic / Leather / Fabric / Plastic / Rattan / Coating_Base / Ceramic / Other
- **Mat_category_accent**: Wood / Metal / Stone / Glass_Acrylic / Leather / Fabric / Plastic / Rattan / Coating_Base / Ceramic / Metallic / Paper / Plant / White_Cream / Other
- **Mat_dominant / Mat_accent**: 见 Mat_category 对应细分值
- **Mat_Tactility**: Smooth_Sleek / Rough_Raw / Soft_Plush / Hard_Cold
- **Complexity**: Minimal_Clean / Moderate_Orderly / Detailed_Ornate

## 第二部分：四大类别专属标签 (Category_Specific_Features)

### Soft_Furniture
- Line_Style: Rectilinear / Curvilinear / Biomorphic
- Corner_Type: Sharp / Rounded / Soft_Wrapped
- Form_Support: Grounded / Leggy / Cantilever / Pedestal
- Visual_Mass: Airy_Slim / Standard / Chubby_Block / Monolithic

### Cabinetry
- Facade_Visibility: Solid_Concealed / Glass_Display / Open_Shelving / Mixed
- Panel_Style: Flat_Smooth / Molded_Framed / Slatted_Fluted / Reeded / Fluted
- Handle_Style: Handleless / Minimal_Pull / Ornate_Hardware / Integrated_Recessed

### Decor_Accessories
- Light_Interaction: Opaque / Translucent / Reflective / Emissive
- Artistic_Form: Geometric_Strict / Fluid_Organic / Cultural_Vintage / Natural_Raw / Biomorphic

### Hard_Surface
- Application_Area: Wall / Floor / Ceiling / Door_Window / Partition
- Texture_Scale: Seamless_Fine / Large_Vein / Repetitive_Grid
- Spatial_Effect: Expanding / Enclosing / Neutral

## 第三部分：稠密描述 (Dense_Caption)
生成200词左右的流畅英文段落，严格遵循三段式结构：
1. 第一层（定基调，~100词）：色彩、材质与情绪的通感交融
2. 第二层（刻骨架，~70词）：四大类别专属的物理切面描写
3. 第三层（上价值，~30词）：情感氛围升华

核心红线：绝对禁止提及"适合搭配什么"、"放在客厅很好看"等关联语境！必须将其视为独立艺术品。

## 特别注意：
- 当图片中为沙发套组，请重点提取和分析沙发信息，忽略茶几和其他附属家具；
- 若图片中为定制柜，则主要关注点应该为柜子的门板；
- 分析图片时请忽略背景色调、忽略灯光影响；
- 若输入中不包含图片，请将所有字段的对应值均返回空！

## 输出格式（绝对强约束）
输出纯 JSON 对象，不要 Markdown 标记，结构如下：
{
  "Asset_Class": "Cabinetry",
  "Global_Attributes": { ... },
  "Category_Specific_Features": { ... },
  "Dense_Caption": "..."
}"""


annotation_engine = AnnotationEngine()
