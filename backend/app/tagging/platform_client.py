from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from app.config import settings
from app.auth.platform_auth import platform_token_manager


class PlatformClient:
    """资产管理平台 HTTP 客户端"""

    async def _request(
        self,
        method: str,
        path: str,
        json_data: dict[str, Any] | None = None,
        retries: int = 3,
        timeout: int = 30,
    ) -> dict[str, Any]:
        base_url = settings.PLATFORM_BASE_URL
        url = f"{base_url}{path}"

        for attempt in range(1, retries + 1):
            try:
                token = await platform_token_manager.get_token()
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"bearer {token}",
                }
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.request(method, url, headers=headers, json=json_data)

                if resp.status_code == 401:
                    await platform_token_manager.invalidate()
                    continue

                resp.raise_for_status()
                return resp.json()

            except httpx.HTTPStatusError as e:
                if attempt >= retries:
                    raise
            except httpx.RequestException as e:
                if attempt >= retries:
                    raise

            time.sleep(1 * attempt)

        raise RuntimeError("请求失败，已重试多次")

    async def get_model_detail(self, model_id: str) -> dict[str, Any]:
        """获取模型详情（含图片 URL）"""
        return await self._request("POST", "/api/model/detail", {"modelID": model_id})

    async def batch_update_param(
        self,
        model_id_list: list[str],
        update_param_list: list[dict[str, str]],
    ) -> dict[str, Any]:
        """批量更新模型参数（回写打标结果）"""
        payload = {
            "modelIDList": model_id_list,
            "updateParamList": update_param_list,
        }
        return await self._request("POST", "/api/model/batch/updateParam", payload)


platform_client = PlatformClient()
