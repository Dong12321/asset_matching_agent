"""Run D3 reference-image pre-chain checks through vision and Stage 1-3.

This runner uses the configured VL model and public reference-image URLs. It records
the structured A3-v1 result, Stage 1 focus, Stage 1.5 retrieval constraints, and the
Stage 2/3 selected-asset plan. It is not the formal A3 acceptance runner: Stage 4 and
rendering are intentionally not executed.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import socket
import sys
import tempfile
import time
import urllib.request
from urllib.parse import quote, unquote, urlparse
from datetime import datetime
from pathlib import Path
from typing import Any


_CWD = Path.cwd().resolve()
BACKEND_ROOT = _CWD if (_CWD / "app").is_dir() else Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.chat.agent.llm import agent_llm  # noqa: E402
from app.config import settings  # noqa: E402
from app.chat.agent.tools.style_match.shared.image_understand import (  # noqa: E402
    understand_reference_images,
)
from app.chat.agent.tools.style_match.shared.models import AssetTask  # noqa: E402
from app.chat.agent.tools.style_match.shared.reference_schema import (  # noqa: E402
    format_reference_context,
    is_usable_reference,
)
from app.chat.agent.tools.style_match.stage1.resolve_rooms_and_cats import (  # noqa: E402
    resolve_rooms_and_cats,
)
from app.chat.agent.tools.style_match.stage1_5.generate_search_context import (  # noqa: E402
    generate_search_contexts,
)
from app.chat.agent.tools.style_match.stage2.search_per_asset import (  # noqa: E402
    search_per_asset,
)
from app.chat.agent.tools.style_match.stage3.select_best_per_asset import (  # noqa: E402
    select_best_per_asset,
)
from tests.fixtures.real_llm import RealLLMCaller  # noqa: E402


DEFAULT_CASES = BACKEND_ROOT / "tests" / "fixtures" / "reference_acceptance_cases.jsonl"
DEFAULT_RESULTS = BACKEND_ROOT / "tests" / "fixtures" / "d3_results_2026-08-13.jsonl"
DEFAULT_REPORT = BACKEND_ROOT / "tests" / "fixtures" / "d3_report_2026-08-13.md"
IMAGE_PROXY = ""


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _download_as_data_url(url: str) -> str:
    cache_dir = Path(tempfile.gettempdir()) / "asset_matching_d3_reference_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / hashlib.sha256(url.encode("utf-8")).hexdigest()
    if cache_path.exists():
        cached = cache_path.read_bytes()
        if cached:
            content_type = mimetypes.guess_type(url.split("?", 1)[0])[0] or "image/jpeg"
            return f"data:{content_type};base64,{base64.b64encode(cached).decode('ascii')}"

    request_url = url
    parsed_url = urlparse(url)
    if parsed_url.netloc == "upload.wikimedia.org":
        parts = parsed_url.path.split("/")
        filename = unquote(parts[-2] if "/thumb/" in parsed_url.path else parts[-1])
        request_url = (
            "https://commons.wikimedia.org/wiki/Special:Redirect/file/"
            f"{quote(filename)}?width=640"
        )
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "asset-matching-agent-d3/1.0"}
    )
    image_proxy = (IMAGE_PROXY or os.getenv("D3_REFERENCE_IMAGE_PROXY", "")).strip()
    opener = (
        urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": image_proxy, "https": image_proxy})
        )
        if image_proxy
        else urllib.request.build_opener()
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with opener.open(request, timeout=30) as response:
                raw = response.read(12 * 1024 * 1024 + 1)
                content_type = response.headers.get_content_type()
            break
        except Exception as exc:
            last_error = exc
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    else:  # pragma: no cover - defensive, loop either breaks or raises
        raise RuntimeError(f"reference image download failed: {last_error}")
    if not raw or len(raw) > 12 * 1024 * 1024:
        raise ValueError("reference image is empty or exceeds 12 MB")
    if not content_type.startswith("image/"):
        content_type = mimetypes.guess_type(url.split("?", 1)[0])[0] or "image/jpeg"
    cache_path.write_bytes(raw)
    return f"data:{content_type};base64,{base64.b64encode(raw).decode('ascii')}"


async def _prepare_image(item: dict[str, Any]) -> dict[str, Any]:
    data_url = await asyncio.to_thread(_download_as_data_url, item["url"])
    return {"type": "image_url", "image_url": {"url": data_url}}


def _build_tasks(matched: dict[str, dict[str, list[str]]]) -> list[AssetTask]:
    tasks: list[AssetTask] = []
    for room_id, categories in matched.items():
        for category, originals in categories.items():
            tasks.append(AssetTask(
                room_id=room_id,
                rule_furniture_index=len(tasks),
                original_category=(originals or [category])[0],
                category=category,
                old_raw_id=f"d3-placeholder-{len(tasks)}",
            ))
    return tasks


def _focus(matched: dict[str, dict[str, list[str]]]) -> dict[str, list[str]]:
    return {room: sorted(categories) for room, categories in sorted(matched.items())}


def _focus_pass(expected: dict[str, Any], actual: dict[str, list[str]]) -> bool:
    required = expected.get("required_focus", {})
    if not all(set(categories).issubset(actual.get(room, [])) for room, categories in required.items()):
        return False
    for room, rule in expected.get("required_any_focus", {}).items():
        matched = set(actual.get(room, [])) & set(rule.get("allowed_categories", []))
        if len(matched) < int(rule.get("min_categories", 1)):
            return False
    return True


def _vision_pass(case: dict[str, Any], result: dict[str, Any]) -> bool:
    if not is_usable_reference(result):
        return False
    allowed = case["expected"].get("allowed_reference_categories", [])
    if allowed and result.get("furniture_type") not in allowed:
        return False
    structured_fields = sum(bool(result.get(field)) for field in (
        "furniture_type", "style", "dominant_colors", "dominant_materials",
        "shape_keywords", "atmosphere",
    ))
    return structured_fields >= int(case["expected"].get("min_structured_fields", 3))


def _tag_pass(case: dict[str, Any], tasks: list[AssetTask], understanding: dict[str, Any]) -> tuple[bool, dict[str, list[str]]]:
    observed: dict[str, set[str]] = {}
    for task in tasks:
        for key, value in task.search_tags.items():
            observed.setdefault(key, set()).add(value)

    expected_tags = dict(case["expected"].get("required_tags", {}))
    if case["expected"].get("inherit_reference_tags", True):
        if understanding.get("style"):
            expected_tags.setdefault("styleList", [understanding["style"]])
        if understanding.get("dominant_colors"):
            expected_tags.setdefault("Hue_category_dominant", [understanding["dominant_colors"][0]])
        if understanding.get("dominant_materials"):
            expected_tags.setdefault("Mat_category_dominant", [understanding["dominant_materials"][0]])

    hits = sum(bool(observed.get(field, set()) & set(values)) for field, values in expected_tags.items())
    required_hits = min(int(case["expected"].get("min_tag_hits", 2)), len(expected_tags))
    return hits >= required_hits, {key: sorted(values) for key, values in sorted(observed.items())}


async def _run_case(case: dict[str, Any], llm: RealLLMCaller, with_retrieval: bool) -> dict[str, Any]:
    case_started = time.perf_counter()
    image_prepare_started = time.perf_counter()
    images = await asyncio.gather(*(_prepare_image(item) for item in case["reference_images"]))
    image_prepare_seconds = time.perf_counter() - image_prepare_started
    vision_started = time.perf_counter()
    understanding = await understand_reference_images(images)
    vision_seconds = time.perf_counter() - vision_started
    vision_ok = _vision_pass(case, understanding)
    query = case["user_input"]
    context = format_reference_context(understanding)
    if context:
        query = f"{query}\n\n{context}".strip()

    scene = case["scene_context"]
    stage1_started = time.perf_counter()
    resolution = await resolve_rooms_and_cats(
        user_input=query,
        available_room_ids=scene["available_room_ids"],
        room_assets_map=scene["room_assets_map"],
        active_focus={},
        prior_user_turns=[],
        llm_caller=llm.call,
    )
    stage1_seconds = time.perf_counter() - stage1_started
    actual_focus = _focus(resolution.matched_by_room)
    focus_ok = _focus_pass(case["expected"], actual_focus)

    stage1_5_started = time.perf_counter()
    tasks = await generate_search_contexts(_build_tasks(resolution.matched_by_room), query)
    stage1_5_seconds = time.perf_counter() - stage1_5_started
    tags_ok, observed_tags = _tag_pass(case, tasks, understanding)
    matching_plan = [
        {
            "room_id": task.room_id,
            "category": task.category,
            "search_query": task.search_query,
            "search_tags": task.search_tags,
            "status": "ready_for_asset_retrieval",
        }
        for task in tasks
    ]
    retrieval_plan: list[dict[str, Any]] = []
    retrieval_status = "not_run"
    retrieval_error = ""
    stage2_seconds = 0.0
    stage3_seconds = 0.0

    if with_retrieval and tasks:
        try:
            stage2_started = time.perf_counter()
            candidates = await search_per_asset(tasks)
            stage2_seconds = time.perf_counter() - stage2_started
            stage3_started = time.perf_counter()
            decisions = await select_best_per_asset(tasks, candidates, use_llm=False)
            stage3_seconds = time.perf_counter() - stage3_started
            retrieval_plan = [
                {
                    "room_id": room.room_id,
                    "category": decision.task.category,
                    "selected_model_id": decision.selected_id,
                    "selected_name": (decision.selected_payload or {}).get("modelName", ""),
                    "candidate_count": len(decision.candidates),
                    "decision_reason": decision.decision_reason,
                }
                for room in decisions for decision in room.decisions
            ]
            retrieval_status = "success" if any(item["selected_model_id"] for item in retrieval_plan) else "no_candidate"
        except Exception as exc:
            retrieval_status = "failed"
            retrieval_error = f"{type(exc).__name__}: {exc}"

    return {
        "case_id": case["case_id"],
        "title": case["title"],
        "model": agent_llm.model,
        "executed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "timings_seconds": {
            "image_prepare": round(image_prepare_seconds, 4),
            "vision": round(vision_seconds, 4),
            "stage1": round(stage1_seconds, 4),
            "stage1_5": round(stage1_5_seconds, 4),
            "stage2_retrieval": round(stage2_seconds, 4),
            "stage3_selection": round(stage3_seconds, 6),
            "case_total": round(time.perf_counter() - case_started, 4),
        },
        "vision_source": "live_model_public_reference_url",
        "reference_understanding": understanding,
        "vision_pass": vision_ok,
        "stage1_focus": actual_focus,
        "stage1_pass": focus_ok,
        "stage1_5_contexts": [
            {"room_id": t.room_id, "category": t.category, "search_query": t.search_query, "search_tags": t.search_tags}
            for t in tasks
        ],
        "observed_tags": observed_tags,
        "stage1_5_pass": tags_ok,
        "retrieval_status": retrieval_status,
        "retrieval_error": retrieval_error,
        "matching_plan": matching_plan,
        "final_asset_plan": retrieval_plan,
        "stage4_render_status": "not_run",
        "stage4_render_reason": "No isolated built platform scene; mutation and rendering were intentionally skipped.",
        "semantic_acceptance_pass": vision_ok and focus_ok and tags_ok,
        "prechain_pass": vision_ok and focus_ok and tags_ok and retrieval_status == "success",
        "manual_visual_review_status": "not_run",
        "acceptance_pass": False,
    }


def _write_report(path: Path, results: list[dict[str, Any]]) -> None:
    count = len(results)
    semantic_passed = sum(
        bool(
            item.get("semantic_acceptance_pass")
            if "semantic_acceptance_pass" in item
            else item.get("vision_pass") and item.get("stage1_pass") and item.get("stage1_5_pass")
        )
        for item in results
    )
    prechain_passed = sum(bool(
        item.get("prechain_pass")
        if "prechain_pass" in item
        else item.get("semantic_acceptance_pass") and item.get("retrieval_status") == "success"
    ) for item in results)
    formal_passed = sum(bool(
        item.get("acceptance_pass")
        and item.get("stage4_render_status") == "success"
        and item.get("manual_visual_review_status") == "passed"
    ) for item in results)
    lines = [
        "# D3 参考图驱动搭配验收报告", "",
        f"- 执行时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 模型：`{agent_llm.model}`", f"- 样本：{count}",
        f"- 视觉 + Stage 1 + Stage 1.5：{semantic_passed}/{count} ({semantic_passed / count:.0%})",
        f"- 含 Stage 2/3 最终资产选型：{prechain_passed}/{count} ({prechain_passed / count:.0%})",
        f"- 正式 A3 通过：{formal_passed}/{count} ({formal_passed / count:.0%})", "",
        "| 样本 | 视觉结构化 | Stage 1 | Stage 1.5 | Stage 2/3 预检 | Stage 4/渲染 | 正式 A3 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for item in results:
        mark = lambda value: "通过" if value else "失败"
        lines.append(
            f"| {item['case_id']} | {mark(item.get('vision_pass'))} | "
            f"{mark(item.get('stage1_pass'))} | {mark(item.get('stage1_5_pass'))} | "
            f"{item.get('retrieval_status', 'not_run')} | "
            f"{item.get('stage4_render_status', 'not_run')} | {mark(False)} |"
        )
    lines += [
        "", "## 判定边界", "",
        "本脚本只做前链路预检。视觉字段来自真实 VL 模型调用；Stage 1/1.5 使用当前代码；"
        "Stage 2/3 在启用检索时生成选型方案。Stage 4、渲染和人工视觉核验未执行，"
        "因此所有样本的正式 A3 结果均为未通过，不能用本报告宣称达到 90% 验收线。", "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


async def _main(args: argparse.Namespace) -> int:
    global IMAGE_PROXY
    IMAGE_PROXY = args.image_proxy
    if args.report_only:
        results = _load_jsonl(args.results)
        _write_report(args.report, results)
        print(f"REPORT {args.report}", flush=True)
        return 0

    cases = _load_jsonl(args.cases)
    existing_by_id: dict[str, dict[str, Any]] = {}
    if args.resume and args.results.exists():
        existing_by_id = {item["case_id"]: item for item in _load_jsonl(args.results)}
    if args.limit:
        cases = cases[:args.limit]
    llm = RealLLMCaller()
    results: list[dict[str, Any]] = []
    retrieval_available = False
    if not args.no_retrieval:
        try:
            with socket.create_connection((settings.QDRANT_HOST, settings.QDRANT_PORT), timeout=2):
                retrieval_available = True
        except OSError as exc:
            print(
                f"RETRIEVAL_BLOCKED Qdrant {settings.QDRANT_HOST}:{settings.QDRANT_PORT}: {exc}",
                flush=True,
            )

    for index, case in enumerate(cases, 1):
        existing = existing_by_id.get(case["case_id"])
        if existing and (
            existing.get("prechain_pass")
            or existing.get("semantic_acceptance_pass")
            and existing.get("retrieval_status") == "success"
        ):
            results.append(existing)
            print(f"[{index}/{len(cases)}] {case['case_id']} resume: keep pre-chain result", flush=True)
            continue
        print(f"[{index}/{len(cases)}] {case['case_id']} {case['title']}", flush=True)
        try:
            result = await _run_case(case, llm, retrieval_available)
            if not args.no_retrieval and not retrieval_available:
                result["retrieval_status"] = "blocked"
                result["retrieval_error"] = (
                    f"Qdrant unavailable at {settings.QDRANT_HOST}:{settings.QDRANT_PORT}"
                )
        except Exception as exc:
            result = {
                "case_id": case["case_id"], "title": case["title"],
                "model": agent_llm.model, "acceptance_pass": False,
                "runner_error": f"{type(exc).__name__}: {exc}",
            }
        results.append(result)
        print(
            f"  PRECHAIN={result.get('prechain_pass')} "
            f"FORMAL_A3={result.get('acceptance_pass')} "
            f"ERROR={result.get('runner_error', '-')}",
            flush=True,
        )

    args.results.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in results) + "\n",
        encoding="utf-8",
    )
    _write_report(args.report, results)
    passed = sum(bool(
        item.get("prechain_pass")
        if "prechain_pass" in item
        else item.get("semantic_acceptance_pass") and item.get("retrieval_status") == "success"
    ) for item in results)
    print(f"PRECHAIN_SUMMARY {passed}/{len(results)}; FORMAL_A3_SUMMARY 0/{len(results)}", flush=True)
    print(f"RESULTS {args.results}\nREPORT {args.report}", flush=True)
    return 0 if passed == len(results) else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--no-retrieval", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--image-proxy", default="")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(_parse_args())))
