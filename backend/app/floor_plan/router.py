from __future__ import annotations

import json
import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.postgres import get_db
from app.auth.dependencies import get_current_user
from app.floor_plan.schemas import (
    FloorPlanSessionOut,
    LayoutRecognitionSubmit,
    BuildSceneSubmit,
    ViewportRenderSubmit,
    TaskQuery,
    # ★ 旧 SelectRoomRequest 已删 (selected_room_id 字段下线)
    FloorPlanStatusResponse,
)
from app.floor_plan.service import (
    get_or_create_floor_plan_session,
    get_floor_plan_session,
    set_floor_plan_image,
    set_layout_recognition_task,
    set_layout_recognition_result,
    set_build_scene_task,
    set_build_scene_result,
    set_task_error,
    # ★ 旧 set_selected_room 已删
    reset_session,
    get_session_status_message_async,
    update_floor_plan_session,
)
from app.floor_plan.platform_client import platform_client, poll_task
from app.chat.service import save_message

router = APIRouter(prefix="/floor-plan", tags=["户型图处理"])


@router.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok"}


@router.get("/sessions/{conv_id}/status", response_model=FloorPlanStatusResponse)
async def get_status(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取户型图处理状态"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        return FloorPlanStatusResponse(
            status="idle",
            message="请上传户型图以开始",
            can_proceed=False,
        )
    return FloorPlanStatusResponse(**await get_session_status_message_async(session, db=db))


@router.post("/sessions/{conv_id}/upload-floor-plan")
async def upload_floor_plan(
    conv_id: str,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """上传户型图"""
    import os
    import uuid

    # 检查会话状态
    session = await get_or_create_floor_plan_session(db, current_user["sub"], conv_id)

    # 保存图片
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "floor_plan.png")[1]
    if settings.LOCAL_DEMO and ext.lower() not in {".png", ".jpg", ".jpeg"}:
        raise HTTPException(status_code=415, detail="请上传 PNG 或 JPG 户型图")
    filename = f"floor_plan_{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"文件大小超过 {settings.MAX_UPLOAD_SIZE_MB}MB 限制")

    with open(filepath, "wb") as f:
        f.write(content)

    # 构建URL：优先使用 PUBLIC_BASE_URL，否则使用 request.base_url
    if settings.PUBLIC_BASE_URL:
        base_url = settings.PUBLIC_BASE_URL.rstrip("/")
    else:
        base_url = str(request.base_url).rstrip("/")
    floor_plan_img_url = f"{base_url}{settings.API_PREFIX}/chat/images/{filename}"

    # 更新会话状态
    await set_floor_plan_image(db, session, floor_plan_img_url)

    return {
        "success": True,
        "floor_plan_img_url": floor_plan_img_url,
        "message": "户型图上传成功",
    }


@router.post("/sessions/{conv_id}/layout-recognition")
async def start_layout_recognition(
    conv_id: str,
    body: LayoutRecognitionSubmit,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """开始布局识别任务"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if session.status in ["layout_recognizing", "building_scene", "rendering"]:
        raise HTTPException(status_code=400, detail="当前有任务正在执行中")

    try:
        # 使用前端上传的户型图 URL
        floor_plan_img_url = body.floor_plan_img_url
        if not floor_plan_img_url:
            raise HTTPException(status_code=400, detail="户型图URL不能为空")

        # 提交布局识别任务
        task_id = await platform_client.submit_layout_recognition(floor_plan_img_url)

        # 更新会话状态
        await set_layout_recognition_task(db, session, task_id)

        return {
            "success": True,
            "task_id": task_id,
            "message": "布局识别任务已提交",
        }
    except ValueError as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=422, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"提交布局识别任务失败: {e}")


@router.post("/sessions/{conv_id}/layout-recognition/poll")
async def poll_layout_recognition(
    conv_id: str,
    body: TaskQuery,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """轮询布局识别任务（阻塞直到完成或超时）"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if session.current_task_id != body.task_id:
        raise HTTPException(status_code=400, detail="任务ID不匹配")

    try:
        # 轮询查询任务
        result = await poll_task(platform_client, "layout_recognition", body.task_id)

        # 提取结果
        task_result = result.get("task_result", {})
        data = task_result.get("data", {})

        layout_id = data.get("layout_id", "")
        result_img_url = data.get("result_img_url", "")

        print(f"[DEBUG] poll layout recognition - layout_id: {layout_id}, result_img_url: {result_img_url}")
        print(f"[DEBUG] task_result keys: {list(task_result.keys())}")
        print(f"[DEBUG] data keys: {list(data.keys())}")
        print(f"[DEBUG] full task_result: {json.dumps(task_result, ensure_ascii=False)[:500]}")

        # 获取结构化数据 - 可能在多个位置
        structural_info = None
        
        # 1. 尝试从 task_result.structural_info 获取
        if task_result.get("structural_info"):
            structural_info = task_result["structural_info"]
            print(f"[DEBUG] structural_info from task_result.structural_info")
        
        # 2. 尝试从 data.structural_info 获取
        elif data.get("structural_info"):
            structural_info = data["structural_info"]
            print(f"[DEBUG] structural_info from data.structural_info")
        
        # 3. 尝试从 task_result.rooms 获取
        elif task_result.get("rooms"):
            structural_info = {"rooms": task_result["rooms"]}
            print(f"[DEBUG] structural_info from task_result.rooms")
        
        # 4. 尝试从 data.rooms 获取
        elif data.get("rooms"):
            structural_info = {"rooms": data["rooms"]}
            print(f"[DEBUG] structural_info from data.rooms")
        
        # 5. 如果都没有，尝试通过API获取
        if not structural_info and layout_id:
            try:
                structural_data = await platform_client.get_structural_info(layout_id)
                print(f"[DEBUG] get_structural_info response: {structural_data.get('code')}")
                if structural_data.get("code") in (0, 200):
                    structural_info = structural_data.get("data", {})
            except Exception as e:
                print(f"获取结构化数据失败: {e}")

        if not structural_info:
            structural_info = {}
            
        print(f"[DEBUG] final structural_info: {bool(structural_info)}, rooms count: {len(structural_info.get('rooms', [])) if structural_info else 0}")

        # 更新会话状态
        await set_layout_recognition_result(
            db,
            session,
            layout_id,
            result_img_url,
            structural_info,
        )

        return {
            "success": True,
            "layout_id": layout_id,
            "result_img_url": result_img_url,
            "message": "布局识别完成",
        }
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"轮询布局识别任务失败: {e}")


@router.post("/sessions/{conv_id}/build-scene")
async def start_build_scene(
    conv_id: str,
    body: BuildSceneSubmit,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """开始场景搭建任务"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if session.status in ["layout_recognizing", "building_scene", "rendering"]:
        raise HTTPException(status_code=400, detail="当前有任务正在执行中")

    try:
        # 提交场景搭建任务
        task_id = await platform_client.submit_build_scene(body.layout_id, body.design_style)

        # 更新会话状态（保存 design_style）
        await set_build_scene_task(db, session, task_id)
        from app.floor_plan.service import update_floor_plan_session
        await update_floor_plan_session(db, session, design_style=body.design_style)

        return {
            "success": True,
            "task_id": task_id,
            "message": "场景搭建任务已提交",
        }
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"提交场景搭建任务失败: {e}")


@router.post("/sessions/{conv_id}/build-scene/poll")
async def poll_build_scene(
    conv_id: str,
    body: TaskQuery,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """轮询场景搭建任务（阻塞直到完成或超时）"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if session.current_task_id != body.task_id:
        raise HTTPException(status_code=400, detail="任务ID不匹配")

    try:
        # 轮询查询任务
        result = await poll_task(platform_client, "build_scene", body.task_id)

        # 提取结果
        task_result = result.get("task_result", {})
        data = task_result.get("data", {})

        scene_id = data.get("scene_id", "")
        scene_version = data.get("scene_version", 1)
        assets = data.get("assets", [])
        viewports = data.get("viewports", [])

        # 更新会话状态
        await set_build_scene_result(
            db,
            session,
            scene_id,
            scene_version,
            assets,
            viewports,
        )

        return {
            "success": True,
            "scene_id": scene_id,
            "scene_version": scene_version,
            "viewports": viewports,
            "asset_count": len(assets),
            "message": "场景搭建完成",
        }
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"轮询场景搭建任务失败: {e}")


@router.get("/sessions/{conv_id}/structural-info")
async def get_structural_info(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取场景布局结构化数据"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if not session.scene_id:
        raise HTTPException(status_code=400, detail="尚未完成场景搭建")

    try:
        result = await platform_client.get_structural_info(
            session.scene_id,
            session.scene_version or 1,
        )

        if result.get("code") != 0:
            raise Exception(f"获取结构化数据失败: {result}")

        # 更新会话中的结构化数据
        structural_info = result["data"].get("structural_info", "")
        if structural_info and not settings.LOCAL_DEMO:
            await set_layout_recognition_result(
                db,
                session,
                session.layout_id,
                session.layout_result_img_url,
                json.loads(structural_info) if isinstance(structural_info, str) else structural_info,
            )

        return {
            "success": True,
            "data": result["data"],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取结构化数据失败: {e}")


@router.get("/sessions/{conv_id}/assets")
async def get_assets(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取场景资产列表"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if not session.scene_assets:
        raise HTTPException(status_code=400, detail="尚未完成场景搭建")

    assets = json.loads(session.scene_assets)
    return {
        "success": True,
        "assets": assets,
        "count": len(assets),
    }


@router.get("/sessions/{conv_id}/rooms")
async def get_rooms(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取户型图房间列表"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    print(f"[DEBUG] get_rooms - session.status: {session.status}, layout_structural_info length: {len(session.layout_structural_info) if session.layout_structural_info else 0}")
    
    if not session.layout_structural_info:
        raise HTTPException(status_code=400, detail="尚未完成布局识别")

    try:
        structural_info = json.loads(session.layout_structural_info)
        rooms = structural_info.get("rooms", [])
        print(f"[DEBUG] get_rooms - parsed rooms count: {len(rooms)}")
    except Exception as e:
        print(f"[DEBUG] get_rooms - failed to parse layout_structural_info: {e}")
        raise HTTPException(status_code=500, detail=f"解析房间数据失败: {e}")

    # 简化房间信息返回
    room_list = []
    for room in rooms:
        room_list.append({
            "id": room.get("_id", ""),
            "type": room.get("room_type", ""),
            "name": room.get("name", ""),
            "area": room.get("area", 0),
            "floor_plan": room.get("floor_plan", []),
        })

    return {
        "success": True,
        "rooms": room_list,
        "count": len(room_list),
        "scale": structural_info.get("scale"),
        "plate_box": structural_info.get("plate_box"),
        "camera": structural_info.get("camera"),
    }


@router.post("/sessions/{conv_id}/reset")
async def reset_floor_plan_session(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """重置户型图会话（保留户型图）"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    await reset_session(db, session)

    return {
        "success": True,
        "message": "会话已重置",
    }


@router.post("/sessions/{conv_id}/render-viewport")
async def start_render_viewport(
    conv_id: str,
    body: dict,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """提交视角渲染任务"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if not session.scene_id:
        raise HTTPException(status_code=400, detail="尚未完成场景搭建")

    viewport = body.get("viewport", {})
    if not viewport:
        raise HTTPException(status_code=400, detail="缺少viewport参数")

    # 确保 viewport 是 dict，而不是 JSON 字符串
    if isinstance(viewport, str):
        viewport = json.loads(viewport)

    try:
        task_id = await platform_client.submit_viewport_render(
            session.scene_id,
            int(session.scene_version) if session.scene_version else 1,
            viewport,
        )

        # 更新会话状态
        await update_floor_plan_session(
            db,
            session,
            current_task_id=task_id,
            task_type="viewport_render",
            task_status="running",
            status="rendering",
        )

        return {
            "success": True,
            "task_id": task_id,
            "message": "视角渲染任务已提交",
        }
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"提交渲染任务失败: {e}")


@router.post("/sessions/{conv_id}/render-viewport/poll")
async def poll_render_viewport(
    conv_id: str,
    body: TaskQuery,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """轮询视角渲染任务（阻塞式，后端自动循环直到完成或超时）

    与布局识别、搭建场景的轮询机制一致：
    后端自动循环查询，每次间隔3秒，最多60次（约3分钟），
    直到 task_status == 3（完成）或 task_status == 4（失败）。
    """
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    try:
        # 直接循环查询，与 check_render.py 方式一致
        max_retries = 60
        interval = 3
        result = None

        for i in range(max_retries):
            result = await platform_client.query_viewport_render(body.task_id)
            task_status = result.get("task_status")

            if task_status == 3:
                # 渲染完成
                break
            elif task_status == 4:
                # 渲染失败
                break
            else:
                # 仍在处理中（0=排队, 1=准备, 2=运行中），等待后重试
                await asyncio.sleep(interval)

        if result is None:
            raise Exception("查询渲染任务无响应")

        task_result = result.get("task_result", {})
        data = task_result.get("data", {}) or {}
        task_status = result.get("task_status")

        # 更新会话状态
        if task_status == 3:
            await update_floor_plan_session(
                db,
                session,
                task_status="success",
                status="render_done",
            )
        elif task_status == 4:
            await set_task_error(db, session, "渲染任务执行异常")

        success = task_status == 3
        return {
            "success": success,
            "task_status": task_status,
            "result_img_url": data.get("result_img_url"),
            "room_name": data.get("room_name"),
            "visible_assets": data.get("visible_assets", []),
            "message": "渲染完成" if task_status == 3 else ("渲染失败" if task_status == 4 else "渲染超时"),
        }
    except Exception as e:
        await set_task_error(db, session, str(e))
        raise HTTPException(status_code=500, detail=f"轮询渲染任务失败: {e}")


@router.get("/sessions/{conv_id}/viewports")
async def get_viewports(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取场景可用机位列表"""
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if not session.scene_id:
        raise HTTPException(status_code=400, detail="尚未完成场景搭建")

    try:
        result = await platform_client.get_structural_info(
            session.scene_id,
            session.scene_version or 1,
        )

        if result.get("code") not in (0, 200):
            raise Exception(f"获取结构化数据失败: {result}")

        data = result.get("data", {})
        viewports = data.get("viewports", [])

        return {
            "success": True,
            "viewports": viewports,
            "count": len(viewports),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取机位列表失败: {e}")


@router.post("/sessions/{conv_id}/batch-render")
async def batch_render_viewports(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """场景搭建完成后，自动并发渲染客厅/餐厅/卧室的初版效果图

    从 viewports 中筛选 livingroom_0 / diningroom_0 / bedroom_0，
    并发提交渲染任务并轮询，返回3张图片URL。
    """
    session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if not session.scene_id:
        raise HTTPException(status_code=400, detail="尚未完成场景搭建")

    # 1. 获取 viewports
    viewports = []
    if session.scene_viewports:
        try:
            viewports = json.loads(session.scene_viewports)
        except Exception:
            pass

    if not viewports:
        try:
            result = await platform_client.get_structural_info(
                session.scene_id, session.scene_version or 1
            )
            if result.get("code") in (0, 200):
                data = result.get("data", {})
                viewports = data.get("viewports", [])
                if not viewports:
                    raw = data.get("structural_info", "")
                    if raw:
                        si = json.loads(raw) if isinstance(raw, str) else raw
                        viewports = si.get("viewports", []) if isinstance(si, dict) else []
                if viewports:
                    await update_floor_plan_session(
                        db, session,
                        scene_viewports=json.dumps(viewports, ensure_ascii=False),
                    )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"获取视角配置失败: {e}")

    if not viewports:
        raise HTTPException(status_code=400, detail="未找到可用视角配置")

    # 2. 筛选目标房间: livingroom_0(客厅), kitchen_0(餐厅), bedroom_0(卧室)
    # 每个房间只取一个 viewport（优先 type=normal，否则取第一个）
    target_room_ids = ["livingroom_0", "kitchen_0", "bedroom_0"]
    if settings.LOCAL_DEMO and any(vp.get("room_id") == "diningroom_0" for vp in viewports if isinstance(vp, dict)):
        target_room_ids = ["livingroom_0", "diningroom_0", "bedroom_0"]
    room_viewport_map: dict[str, dict] = {}
    for vp in viewports:
        if not isinstance(vp, dict):
            continue
        room_id = vp.get("room_id", "")
        if room_id not in target_room_ids:
            continue
        # 优先取 type=normal 的 viewport
        if room_id not in room_viewport_map:
            room_viewport_map[room_id] = vp
        elif vp.get("type") == "normal" and room_viewport_map[room_id].get("type") != "normal":
            room_viewport_map[room_id] = vp

    target_viewports = list(room_viewport_map.values())

    if not target_viewports:
        available = [vp.get("room_id", "") for vp in viewports if isinstance(vp, dict)]
        raise HTTPException(
            status_code=400,
            detail=f"未找到目标房间视角(livingroom_0/kitchen_0/bedroom_0)，可用room_id: {available}",
        )

    # 3. 并发提交渲染任务
    async def submit_and_poll(vp: dict) -> dict:
        """提交单个渲染任务并轮询等待结果"""
        room_id = vp.get("room_id", "")
        vp_name = vp.get("name", room_id)
        try:
            task_id = await platform_client.submit_viewport_render(
                session.scene_id,
                session.scene_version or 1,
                vp,
            )
            poll_result = await poll_task(
                platform_client, "render", task_id,
                max_retries=60, interval=3,
            )
            task_result = poll_result.get("task_result", {})
            data = task_result.get("data", {}) if isinstance(task_result, dict) else {}
            image_url = data.get("result_img_url", "") if isinstance(data, dict) else ""
            return {
                "room_id": room_id,
                "viewport_name": vp_name,
                "image_url": image_url,
                "success": True,
            }
        except Exception as e:
            return {
                "room_id": room_id,
                "viewport_name": vp_name,
                "image_url": "",
                "success": False,
                "error": str(e),
            }

    results = await asyncio.gather(*[submit_and_poll(vp) for vp in target_viewports])

    # 4. 更新会话状态
    await update_floor_plan_session(
        db, session,
        status="render_done",
        task_status="success",
    )

    # 5. 持久化渲染结果为助手消息（确保历史会话可查看）
    success_renders = [r for r in results if r.get("success") and r.get("image_url")]
    if success_renders:
        room_names = "、".join(r["viewport_name"] for r in success_renders)
        fail_count = len(results) - len(success_renders)
        fail_note = f"（{fail_count}个视角渲染失败）" if fail_count > 0 else ""
        content = f"**初版效果图**{fail_note}\n\n已生成：{room_names}\n\n可以点击右侧房间查看视角，或直接输入家具替换需求。"
        if settings.LOCAL_DEMO:
            content += "\n\n本地效果图使用简化场景，不等同于原平台的实物模型渲染。"
        image_urls = [r["image_url"] for r in success_renders]
        await save_message(db, conv_id, "assistant", content, images=image_urls)

    return {
        "success": True,
        "renders": results,
        "message": f"批量渲染完成，成功 {sum(1 for r in results if r['success'])}/{len(results)}",
    }
