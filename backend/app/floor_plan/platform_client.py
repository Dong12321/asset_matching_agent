from __future__ import annotations

import asyncio
import hmac
import hashlib
import time
import json
from typing import Optional

import httpx

from app.config import settings


PLATFORM_BASE_URL = settings.PLATFORM_BASE_URL or "https://mh-admin.x-era.com"
API_BASE_URL = settings.PLATFORM_API_BASE_URL or "https://mh-algorithm-api.test.x-era.com"

AK = settings.PLATFORM_AK or "ak_8f2d7s9k1x0b6n4m"
SK = settings.PLATFORM_SK or "sk_5r7g3p2a9q8w0e1z"


def generate_signature(ak: str, sk: str, timestamp: str) -> str:
    """生成签名"""
    content = f"{ak},{timestamp}"
    hmac_obj = hmac.new(sk.encode(), content.encode(), hashlib.sha256)
    return hmac_obj.hexdigest().lower()


class PlatformClient:
    """平台API客户端"""

    def __init__(self):
        self.token: Optional[str] = None
        self.token_expires_at: float = 0

    async def _get_token(self) -> str:
        """获取或刷新token"""
        if self.token and time.time() < self.token_expires_at - 300:
            return self.token

        timestamp = str(int(time.time()))
        signature = generate_signature(AK, SK, timestamp)

        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{PLATFORM_BASE_URL}/api/auth/akLogin",
                json={"ak": AK, "timestamp": timestamp, "signature": signature},
            )
            data = resp.json()
            if data.get("code") not in (0, 200):
                raise Exception(f"获取token失败: {data}")

            self.token = data["data"]["token"]
            self.token_expires_at = time.time() + 7200  # 2小时有效期
            return self.token

    async def _request(
        self,
        method: str,
        url: str,
        json_data: dict = None,
        params: dict = None,
        timeout: int = 30,
    ) -> dict:
        """发送请求"""
        token = await self._get_token()
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"bearer {token}",
        }

        async with httpx.AsyncClient(timeout=timeout) as client:
            if method == "GET":
                resp = await client.get(url, headers=headers, params=params)
            elif method == "POST":
                resp = await client.post(url, json=json_data, headers=headers)
            else:
                raise ValueError(f"不支持的HTTP方法: {method}")

            if resp.status_code >= 400:
                raise Exception(f"平台接口错误 {resp.status_code}: URL={url}, 请求体={json_data}, 响应={resp.text}")
            return resp.json()

    # ========== 布局识别 ==========

    async def submit_layout_recognition(self, floor_plan_img_url: str) -> str:
        """提交布局识别任务，返回task_id"""
        payload = {
            "request_settings": {"callback_url": "", "passthrough": ""},
            "floor_plan_img_url": floor_plan_img_url,
        }
        data = await self._request(
            "POST",
            f"{API_BASE_URL}/task/floor_plan/layout_recognition/submit",
            json_data=payload,
        )
        if data.get("code") not in (0, 200):
            raise Exception(f"提交布局识别任务失败: {data}")
        if "task_id" not in data:
            raise Exception(f"平台响应格式异常: {data}")
        return data["task_id"]

    async def query_layout_recognition(self, task_id: str) -> dict:
        """查询布局识别任务状态"""
        payload = {"task_id": task_id}
        return await self._request(
            "POST",
            f"{API_BASE_URL}/task/floor_plan/layout_recognition/query",
            json_data=payload,
        )

    # ========== 场景搭建 ==========

    async def submit_build_scene(self, layout_id: str, design_style: int = 0) -> str:
        """提交场景搭建任务，返回task_id"""
        payload = {
            "request_settings": {"callback_url": "", "passthrough": ""},
            "layout_id": layout_id,
            "design_style": design_style,
        }
        data = await self._request(
            "POST",
            f"{API_BASE_URL}/task/three_d/build_scene_v2/submit",
            json_data=payload,
        )
        if data.get("code") not in (0, 200):
            raise Exception(f"提交场景搭建任务失败: {data}")
        if "task_id" not in data:
            raise Exception(f"平台响应格式异常: {data}")
        return data["task_id"]

    async def query_build_scene(self, task_id: str) -> dict:
        """查询场景搭建任务状态"""
        payload = {"task_id": task_id}
        return await self._request(
            "POST",
            f"{API_BASE_URL}/task/three_d/build_scene_v2/query",
            json_data=payload,
        )

    # ========== 获取结构化数据 ==========

    async def get_structural_info(self, scene_id: str, scene_version: int = 1) -> dict:
        """获取场景布局结构化数据"""
        return await self._request(
            "GET",
            f"{API_BASE_URL}/scenes/{scene_id}/structural_info_output",
            params={"scene_version": scene_version},
        )

    # ========== 视角渲染 ==========

    async def submit_viewport_render(
        self,
        scene_id: str,
        scene_version: int,
        viewport: dict,
    ) -> str:
        """提交视角渲染任务，返回task_id"""
        payload = {
            "request_settings": {"callback_url": "", "passthrough": ""},
            "scene_id": scene_id,
            "viewport": viewport,
        }
        # scene_version 为 0 时表示使用默认版本，不传入
        if scene_version and scene_version > 0:
            payload["scene_version"] = scene_version
        data = await self._request(
            "POST",
            f"{API_BASE_URL}/task/three_d/viewport_render_v2/submit",
            json_data=payload,
        )
        if data.get("code") not in (0, 200):
            raise Exception(f"提交视角渲染任务失败: {data}")
        if "task_id" not in data:
            raise Exception(f"平台响应格式异常: {data}")
        return data["task_id"]

    async def query_viewport_render(self, task_id: str) -> dict:
        """查询视角渲染任务状态"""
        payload = {"task_id": task_id}
        return await self._request(
            "POST",
            f"{API_BASE_URL}/task/three_d/viewport_render_v2/query",
            json_data=payload,
        )

    # ========== 布局识别结果写入 ==========

    async def write_layout_result(
        self,
        structural_info: str,
        floor_plan_img_url: str = "",
        area: float = 120,
        source: str = "",
    ) -> dict:
        """提交修改后的布局识别结果，返回新的 layout_id"""
        payload = {
            "request_settings": {"callback_url": "", "passthrough": ""},
            "floor_plan_img_url": floor_plan_img_url,
            "area": area,
            "structural_info": structural_info,
            "source": source,
        }
        return await self._request(
            "POST",
            f"{API_BASE_URL}/task/floor_plan/layout_recognition/operation/write_result",
            json_data=payload,
        )


# 全局客户端实例
platform_client = PlatformClient()


async def poll_task(
    client: PlatformClient,
    task_type: str,
    task_id: str,
    max_retries: int = 120,
    interval: int = 3,
) -> dict:
    """轮询查询任务状态

    Args:
        client: 平台客户端
        task_type: 任务类型 (layout_recognition / build_scene / render)
        task_id: 任务ID
        max_retries: 最大重试次数
        interval: 轮询间隔（秒）

    Returns:
        任务完成后的结果
    """
    query_methods = {
        "layout_recognition": client.query_layout_recognition,
        "build_scene": client.query_build_scene,
        "render": client.query_viewport_render,
        "viewport_render": client.query_viewport_render,
    }

    query_method = query_methods.get(task_type)
    if not query_method:
        raise ValueError(f"未知的任务类型: {task_type}")

    for i in range(max_retries):
        result = await query_method(task_id)

        # 查询接口直接返回任务状态，不需要判断 code
        task_status = result.get("task_status")
        if task_status is None:
            raise Exception(f"查询任务响应格式异常: {result}")

        if task_status == 3:  # 完成
            return result
        elif task_status == 4:  # 失败
            raise Exception(f"任务执行失败: {result.get('task_result', {})}")

        await asyncio.sleep(interval)

    raise TimeoutError(f"任务轮询超时，task_id: {task_id}")
