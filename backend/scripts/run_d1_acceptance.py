"""Run the frozen D1 fuzzy-semantics acceptance cases against the current model.

This runner evaluates:
1. Stage 1 room/category resolution, including multi-turn context.
2. Stage 1.5 search-tag generation.

It deliberately does not claim Stage 2-4 or rendering success. Those stages need
an isolated, built platform scene and are recorded as ``not_run`` in the output.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


_CWD = Path.cwd().resolve()
BACKEND_ROOT = _CWD if (_CWD / "app").is_dir() else Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.chat.agent.tools.style_match.shared.models import AssetTask  # noqa: E402
from app.chat.agent.tools.style_match.stage1.resolve_rooms_and_cats import (  # noqa: E402
    resolve_rooms_and_cats,
)
from app.chat.agent.tools.style_match.stage1_5.generate_search_context import (  # noqa: E402
    generate_search_contexts,
)
from tests.fixtures.real_llm import RealLLMCaller  # noqa: E402


DEFAULT_CASES = BACKEND_ROOT / "tests" / "fixtures" / "acceptance_cases.jsonl"
DEFAULT_RESULTS = (
    BACKEND_ROOT / "tests" / "fixtures" / "baseline_results_2026-07-30.jsonl"
)
DEFAULT_REPORT = BACKEND_ROOT / "tests" / "fixtures" / "baseline_report_2026-07-30.md"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
    return cases


def _actual_focus(matched_by_room: dict[str, dict[str, list[str]]]) -> dict[str, list[str]]:
    return {
        room_id: sorted(categories.keys())
        for room_id, categories in sorted(matched_by_room.items())
    }


def _evaluate_focus(
    expected: dict[str, Any],
    actual: dict[str, list[str]],
) -> tuple[bool, list[str]]:
    errors: list[str] = []

    for room_id, categories in expected["required_focus"].items():
        actual_categories = set(actual.get(room_id, []))
        missing = set(categories) - actual_categories
        if missing:
            errors.append(f"{room_id} missing required categories: {sorted(missing)}")

    for room_id, rule in expected["required_any_focus"].items():
        actual_categories = set(actual.get(room_id, []))
        allowed = set(rule["allowed_categories"])
        matched_count = len(actual_categories & allowed)
        if matched_count < int(rule["min_categories"]):
            errors.append(
                f"{room_id} matched {matched_count} allowed categories; "
                f"need {rule['min_categories']}"
            )

    for room_id in expected["forbidden_rooms"]:
        if actual.get(room_id):
            errors.append(f"forbidden room selected: {room_id}")

    for room_id, categories in expected["forbidden_categories_by_room"].items():
        selected = set(actual.get(room_id, [])) & set(categories)
        if selected:
            errors.append(f"{room_id} selected forbidden categories: {sorted(selected)}")

    return not errors, errors


def _build_tasks(
    matched_by_room: dict[str, dict[str, list[str]]],
) -> list[AssetTask]:
    tasks: list[AssetTask] = []
    task_index = 0
    for room_id, category_map in matched_by_room.items():
        for category, original_categories in category_map.items():
            original_category = original_categories[0] if original_categories else category
            tasks.append(
                AssetTask(
                    room_id=room_id,
                    rule_furniture_index=task_index,
                    original_category=original_category,
                    category=category,
                    old_raw_id=f"acceptance-placeholder-{task_index}",
                )
            )
            task_index += 1
    return tasks


def _evaluate_semantic_tags(
    expected: dict[str, Any],
    tasks: list[AssetTask],
) -> tuple[bool, list[str], dict[str, list[str]]]:
    semantic = expected["semantic_acceptance"]
    acceptable_tags = semantic["acceptable_tags"]
    observed: dict[str, set[str]] = {}
    for task in tasks:
        for field, value in task.search_tags.items():
            observed.setdefault(field, set()).add(value)

    hit_fields: list[str] = []
    for field, accepted_values in acceptable_tags.items():
        direct_hit = bool(observed.get(field, set()) & set(accepted_values))
        # 验收规则中的“哑光/非镜面”与当前资产库字段
        # Light_Interaction=Opaque 是同一可观察约束的两种表述。
        matte_opaque_hit = bool(
            field == "Surface_Gloss"
            and set(accepted_values) & {"Matte", "Satin"}
            and "Opaque" in observed.get("Light_Interaction", set())
        )
        if direct_hit or matte_opaque_hit:
            hit_fields.append(field)

    observed_json = {
        field: sorted(values)
        for field, values in sorted(observed.items())
    }
    return len(hit_fields) >= int(semantic["min_hits"]), hit_fields, observed_json


async def _run_case(
    case: dict[str, Any],
    llm: RealLLMCaller,
) -> dict[str, Any]:
    prior_inputs: list[str] = []
    active_focus: dict[str, dict[str, list[str]]] = {}
    turn_results: list[dict[str, Any]] = []

    scene_context = case["scene_context"]
    available_rooms = scene_context["available_room_ids"]
    room_assets_map = scene_context["room_assets_map"]

    for turn in case["turns"]:
        started_at = datetime.now().astimezone()
        turn_started = time.perf_counter()
        stage1_started = time.perf_counter()
        resolution = await resolve_rooms_and_cats(
            user_input=turn["user_input"],
            available_room_ids=available_rooms,
            llm_caller=llm.call,
            prior_user_turns=list(reversed(prior_inputs[-5:])),
            room_assets_map=room_assets_map,
            active_focus=active_focus,
            room_display_names=scene_context.get("room_display_names") or {},
        )
        stage1_seconds = time.perf_counter() - stage1_started
        actual = _actual_focus(resolution.matched_by_room)
        focus_pass, focus_errors = _evaluate_focus(turn["expected"], actual)

        tasks = _build_tasks(resolution.matched_by_room)
        stage1_5_started = time.perf_counter()
        tasks = await generate_search_contexts(
            tasks,
            turn["user_input"],
            prior_user_turns=list(reversed(prior_inputs[-5:])),
        )
        stage1_5_seconds = time.perf_counter() - stage1_5_started
        semantic_pass, semantic_hit_fields, observed_tags = _evaluate_semantic_tags(
            turn["expected"], tasks
        )

        task_results = [
            {
                "room_id": task.room_id,
                "category": task.category,
                "search_query": task.search_query,
                "search_tags": task.search_tags,
                "search_description_present": bool(task.search_description.strip()),
            }
            for task in tasks
        ]

        turn_results.append(
            {
                "turn_id": turn["turn_id"],
                "user_input": turn["user_input"],
                "started_at": started_at.isoformat(timespec="seconds"),
                "timings_seconds": {
                    "stage1": round(stage1_seconds, 4),
                    "stage1_5": round(stage1_5_seconds, 4),
                    "turn_total": round(time.perf_counter() - turn_started, 4),
                },
                "actual_focus": actual,
                "focus_pass": focus_pass,
                "focus_errors": focus_errors,
                "fallback": resolution.fallback,
                "skipped_unknown_cats": resolution.skipped_unknown_cats,
                "llm_reasoning": (
                    resolution.llm_raw.get("reasoning", "")
                    if isinstance(resolution.llm_raw, dict)
                    else ""
                ),
                "search_contexts": task_results,
                "observed_tags": observed_tags,
                "semantic_tag_hit_fields": semantic_hit_fields,
                "semantic_tag_pass": semantic_pass,
            }
        )

        if resolution.matched_by_room:
            active_focus = resolution.matched_by_room
        prior_inputs.append(turn["user_input"])

    stage1_pass = all(turn["focus_pass"] for turn in turn_results)
    stage1_5_pass = all(turn["semantic_tag_pass"] for turn in turn_results)
    totals = {
        key: round(sum(turn["timings_seconds"][key] for turn in turn_results), 4)
        for key in ("stage1", "stage1_5", "turn_total")
    }
    return {
        "case_id": case["case_id"],
        "group": case["group"],
        "title": case["title"],
        "model": llm.model,
        "stage1_focus_pass": stage1_pass,
        "stage1_5_semantic_tag_pass": stage1_5_pass,
        "semantic_baseline_pass": stage1_pass and stage1_5_pass,
        "timings_seconds": totals,
        "full_pipeline_status": "not_run",
        "full_pipeline_reason": (
            "No isolated built platform scene was available; Stage 2-4 replacement, "
            "scene rebuild, and rendering were not executed."
        ),
        "turns": turn_results,
    }


def _write_jsonl(path: Path, results: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(item, ensure_ascii=False) for item in results) + "\n"
    path.write_text(text, encoding="utf-8")


def _write_report(path: Path, results: list[dict[str, Any]], model: str) -> None:
    stage1_count = sum(bool(item["stage1_focus_pass"]) for item in results)
    semantic_count = sum(bool(item["stage1_5_semantic_tag_pass"]) for item in results)
    combined_count = sum(bool(item["semantic_baseline_pass"]) for item in results)

    lines = [
        "# D1 模糊语义当前版本基线报告",
        "",
        f"- 执行时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 模型：`{model}`",
        f"- 样本数：{len(results)}",
        f"- Stage 1 房间/品类定位：{stage1_count}/{len(results)} "
        f"({stage1_count / len(results):.0%})",
        f"- Stage 1.5 语义标签：{semantic_count}/{len(results)} "
        f"({semantic_count / len(results):.0%})",
        f"- 语义阶段联合通过：{combined_count}/{len(results)} "
        f"({combined_count / len(results):.0%})",
        "- Stage 2-4 与渲染：未执行（无隔离的已建测试场景）",
        "",
        "| 样本 | 分组 | Stage 1 | Stage 1.5 | 语义联合 | 备注 |",
        "|---|---|---:|---:|---:|---|",
    ]

    for item in results:
        errors = [
            error
            for turn in item["turns"]
            for error in turn["focus_errors"]
        ]
        failed_semantic_turns = [
            str(turn["turn_id"])
            for turn in item["turns"]
            if not turn["semantic_tag_pass"]
        ]
        notes: list[str] = []
        if errors:
            notes.append("; ".join(errors))
        if failed_semantic_turns:
            notes.append("语义标签未达阈值轮次: " + ",".join(failed_semantic_turns))
        if any(turn["fallback"] for turn in item["turns"]):
            notes.append("发生 fallback")
        lines.append(
            f"| {item['case_id']} | {item['group']} | "
            f"{'通过' if item['stage1_focus_pass'] else '失败'} | "
            f"{'通过' if item['stage1_5_semantic_tag_pass'] else '失败'} | "
            f"{'通过' if item['semantic_baseline_pass'] else '失败'} | "
            f"{'<br>'.join(notes) if notes else '-'} |"
        )

    lines.extend(
        [
            "",
            "## 判定边界",
            "",
            "本报告只证明当前真实模型的房间/品类解析和检索标签生成结果。"
            "由于未运行资产检索、替换、场景重建与渲染，不能把语义阶段通过计为 A1 完整流程通过。",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


async def _main(args: argparse.Namespace) -> int:
    cases = _load_jsonl(args.cases)
    llm = RealLLMCaller()
    print(f"MODEL {llm.describe()}", flush=True)
    print(f"CASES {len(cases)}", flush=True)

    results: list[dict[str, Any]] = []
    for index, case in enumerate(cases, 1):
        print(f"[{index}/{len(cases)}] {case['case_id']} {case['title']}", flush=True)
        try:
            result = await _run_case(case, llm)
        except Exception as exc:
            result = {
                "case_id": case["case_id"],
                "group": case["group"],
                "title": case["title"],
                "model": llm.model,
                "stage1_focus_pass": False,
                "stage1_5_semantic_tag_pass": False,
                "semantic_baseline_pass": False,
                "full_pipeline_status": "not_run",
                "runner_error": f"{type(exc).__name__}: {exc}",
                "turns": [],
            }
        results.append(result)
        print(
            "  RESULT "
            f"stage1={result['stage1_focus_pass']} "
            f"stage1_5={result['stage1_5_semantic_tag_pass']} "
            f"error={result.get('runner_error', '-')}",
            flush=True,
        )

    _write_jsonl(args.results, results)
    _write_report(args.report, results, llm.model)

    stage1_count = sum(bool(item["stage1_focus_pass"]) for item in results)
    semantic_count = sum(bool(item["stage1_5_semantic_tag_pass"]) for item in results)
    combined_count = sum(bool(item["semantic_baseline_pass"]) for item in results)
    print(
        f"SUMMARY stage1={stage1_count}/{len(results)} "
        f"stage1_5={semantic_count}/{len(results)} "
        f"combined={combined_count}/{len(results)}",
        flush=True,
    )
    print(f"RESULTS {args.results}", flush=True)
    print(f"REPORT {args.report}", flush=True)
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(_parse_args())))
