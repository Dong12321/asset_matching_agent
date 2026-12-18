"""Continue a D1/D2 semantic result through Stage 2 retrieval and Stage 3 selection.

This is intentionally read-only: it does not execute Stage 4 scene mutation or rendering.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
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
from app.chat.agent.tools.style_match.stage2.search_per_asset import search_per_asset  # noqa: E402
from app.chat.agent.tools.style_match.stage3.select_best_per_asset import select_best_per_asset  # noqa: E402


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _tasks(contexts: list[dict[str, Any]]) -> list[AssetTask]:
    return [
        AssetTask(
            room_id=item["room_id"],
            rule_furniture_index=index,
            original_category=item["category"],
            category=item["category"],
            old_raw_id=f"d1-audit-{index}",
            search_query=item.get("search_query", ""),
            search_tags=item.get("search_tags", {}),
        )
        for index, item in enumerate(contexts)
    ]


async def _run(source: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for case_index, case in enumerate(source, 1):
        turn_output: list[dict[str, Any]] = []
        for turn in case.get("turns", []):
            tasks = _tasks(turn.get("search_contexts", []))
            stage2_started = time.perf_counter()
            candidates = await search_per_asset(tasks)
            stage2_seconds = time.perf_counter() - stage2_started
            stage3_started = time.perf_counter()
            decisions = await select_best_per_asset(tasks, candidates, use_llm=False)
            stage3_seconds = time.perf_counter() - stage3_started
            selected = [
                {
                    "room_id": room.room_id,
                    "category": decision.task.category,
                    "candidate_count": len(decision.candidates),
                    "selected_model_id": decision.selected_id,
                }
                for room in decisions
                for decision in room.decisions
            ]
            turn_output.append(
                {
                    "turn_id": turn["turn_id"],
                    "task_count": len(tasks),
                    "selected_count": sum(bool(item["selected_model_id"]) for item in selected),
                    "stage2_seconds": round(stage2_seconds, 4),
                    "stage3_seconds": round(stage3_seconds, 6),
                    "selected": selected,
                    "pass": bool(tasks) and all(item["selected_model_id"] for item in selected),
                }
            )
        case_pass = bool(turn_output) and all(turn["pass"] for turn in turn_output)
        output.append(
            {
                "case_id": case["case_id"],
                "semantic_pass": bool(case.get("semantic_baseline_pass")),
                "stage2_3_pass": case_pass,
                "input_to_stage3_pass": bool(case.get("semantic_baseline_pass")) and case_pass,
                "turns": turn_output,
            }
        )
        print(f"[{case_index}/{len(source)}] {case['case_id']} stage2_3={case_pass}", flush=True)
    return output


def _write_report(path: Path, results: list[dict[str, Any]]) -> None:
    turns = [turn for case in results for turn in case["turns"]]
    stage2 = [turn["stage2_seconds"] for turn in turns]
    stage3 = [turn["stage3_seconds"] for turn in turns]
    passed = sum(bool(case["input_to_stage3_pass"]) for case in results)
    lines = [
        "# D1/D2 模糊语义检索与选优复测",
        "",
        f"- 执行时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 输入到 Stage 3 通过：{passed}/{len(results)} ({passed / len(results):.0%})",
        f"- Stage 2 检索平均耗时：{statistics.mean(stage2):.3f} 秒/轮",
        f"- Stage 3 规则选优平均耗时：{statistics.mean(stage3) * 1000:.3f} 毫秒/轮",
        "- Stage 4 场景改写与渲染：未执行（本脚本为只读验收）",
        "",
        "| 样本 | 语义 | 检索/选优 | 输入到 Stage 3 |",
        "|---|---:|---:|---:|",
    ]
    for case in results:
        mark = lambda value: "通过" if value else "失败"
        lines.append(
            f"| {case['case_id']} | {mark(case['semantic_pass'])} | "
            f"{mark(case['stage2_3_pass'])} | {mark(case['input_to_stage3_pass'])} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def _main(args: argparse.Namespace) -> int:
    source = _load_jsonl(args.source)
    results = await _run(source)
    args.results.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in results) + "\n",
        encoding="utf-8",
    )
    _write_report(args.report, results)
    return 0 if all(item["input_to_stage3_pass"] for item in results) else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main(_parse_args())))
