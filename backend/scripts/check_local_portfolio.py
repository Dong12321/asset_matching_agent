"""Check the local front-end proxy against the frozen cases; write per-turn evidence."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import mimetypes
import sys

import httpx

ROOT = Path(__file__).resolve().parents[1]
PROXY = "http://127.0.0.1:5176"
REFERENCE_IDS = [
    ["910000000110"], ["910000000202"], ["910000000103"], ["910000000100"],
    ["910000000106"], ["910000000006"], ["910000000210"],
    ["910000000100", "910000000110"], ["910000000304"], ["910000000100"],
]
LOCAL_ROOMS = {"diningroom_0": "livingroom_0", "study_0": "flex_room_0"}
EXPANDED = [
    ("把客厅的电视墙改成现代简约风，颜色浅一点，线条简洁。", "livingroom_0", ["tv"]),
    ("把客厅的沙发背景墙改成奶油风，整体柔和一些，不要太深。", "livingroom_0", ["sofas_backgroundwall"]),
    ("把客厅的多人沙发换成原木风，浅色布艺，整体轻盈一点。", "livingroom_0", ["sofa"]),
    ("把客厅的边几换成现代简约风，造型简洁，视觉上不要太厚重。", "livingroom_0", ["local_side_table"]),
    ("把客厅的单人沙发换成奶油风，颜色柔和一点，线条圆润。", "livingroom_0", ["separate_sofa"]),
    ("把客厅的地毯换成浅色奶油风，材质柔软一点，不要复杂花纹。", "livingroom_0", ["carpet"]),
    ("把客厅的餐桌椅组合换成原木风，浅木色，整体简洁自然。", "livingroom_0", ["dinning_table", "chair"]),
    ("把客厅的餐厅吊灯换成现代简约风，造型轻盈一些，不要太复杂。", "livingroom_0", ["lighting"]),
    ("把客厅的餐边柜换成奶油风，颜色偏米白，柜体简洁一点。", "livingroom_0", ["dinning_board"]),
    ("把客厅的玄关柜换成原木风，浅木色，整体干净利落。", "livingroom_0", ["entrance_cabinet"]),
    ("把卧室1的衣柜换成现代简约风，颜色浅一点，柜门不要太复杂。", "bedroom_0", ["wardrobe"]),
    ("把卧室1的窗帘换成奶油风，颜色柔和一些，不要太深。", "bedroom_0", ["curtain"]),
]


def load(name):
    return [json.loads(line) for line in (ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def request(client, method, path, **kwargs):
    result = client.request(method, "/api/v1/" + path, **kwargs)
    result.raise_for_status()
    return result


def new_scene(client, token, title):
    client.headers["Authorization"] = f"Bearer {token}"
    conv = request(client, "POST", "chat/conversations", json={"title": "本地回归 · " + title}).json()["id"]
    floor = f"floor-plan/sessions/{conv}/"
    image = request(client, "GET", "local-demo/archive-floor-plan.png").content
    upload = request(client, "POST", floor + "upload-floor-plan",
                     files={"file": ("floor.png", image, "image/png")}).json()

    def task(name, **body):
        task_id = request(client, "POST", floor + name, json=body).json()["task_id"]
        return request(client, "POST", floor + name + "/poll", json={"task_id": task_id}).json()

    layout = task("layout-recognition", floor_plan_img_url=upload["floor_plan_img_url"])
    task("build-scene", layout_id=layout["layout_id"], design_style=9)
    scene = request(client, "GET", floor + "structural-info").json()["data"]["structural_info"]
    return conv, json.loads(scene) if isinstance(scene, str) else scene


def send(client, conv, content, photos=()):
    path = f"chat/conversations/{conv}/messages"
    if photos:
        result = request(client, "POST", path + "-with-image", data={"content": content}, files=photos)
    else:
        result = request(client, "POST", path, json={"content": content})
    events = [json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")]
    if any(event.get("result", {}).get("status") == "needs_confirmation" for event in events):
        confirmed = request(client, "POST", path, json={"content": "确认"})
        events += [json.loads(line[6:]) for line in confirmed.text.splitlines() if line.startswith("data: ")]
    return events


def pairs(mapping):
    return {(LOCAL_ROOMS.get(room, room), cat) for room, cats in mapping.items() for cat in cats}


def evaluate(client, events, expected):
    matches = [event["result"] for event in events if event.get("type") == "tool_call_result"
               and event.get("tool_name") == "style_match"]
    result = matches[-1] if matches else {}
    trace = result.get("pipeline_trace", {})
    required = pairs(expected.get("required_focus", {}))
    any_focus = expected.get("required_any_focus", {})
    allowed = required | pairs({room: value["allowed_categories"] for room, value in any_focus.items()})

    def targets(items):
        return (required <= items <= allowed and all(
            sum((LOCAL_ROOMS.get(room, room), cat) in items for cat in spec["allowed_categories"]) >= spec["min_categories"]
            for room, spec in any_focus.items()
        ))

    stage1 = pairs(trace.get("stage1", {}).get("matched_by_room", {}))
    stage2 = {(row["room_id"], row["category"]) for row in trace.get("stage2", [])
              if row.get("candidate_count", 0) > 0 and row.get("candidate_model_ids")}
    stage3 = {(row["room_id"], row["category"]) for row in trace.get("final_plan", [])
              if row.get("selected_model_id") and row.get("selected_name")}
    semantics = expected.get("semantic_acceptance")
    tag_hits = []
    for row in trace.get("stage1_5", []):
        tags = row.get("search_tags", {})
        if semantics:
            hits = [key for key, allowed_values in semantics["acceptable_tags"].items()
                    if set(tags.get(key, []) if isinstance(tags.get(key), list) else [tags.get(key)]) & set(allowed_values)]
            tag_hits.append([row["room_id"], row["category"], hits])
    image_pairs = set()
    observed = []
    for row in result.get("replacements", []):
        model_id = row.get("model_id")
        if model_id and result.get("status") == "success":
            photo = client.get(f"/api/v1/local-demo/thumbnail/{model_id}")
            observed.append([row["room_id"], row["category"], model_id, photo.status_code])
            if photo.is_success and photo.headers.get("Content-Type", "").startswith("image/") and photo.content:
                image_pairs.add((row["room_id"], row["category"]))
    ref = next((event["result"] for event in events if event["type"] == "reference_image_understanding"), {})
    reference_ok = None
    if expected.get("min_structured_fields"):
        allowed_cats = expected.get("allowed_reference_categories", [])
        field_count = sum(bool(ref.get(key)) for key in
                          ("furniture_type", "style", "dominant_colors", "dominant_materials", "room_guess")
                          if ref.get(key) != "unknown")
        selection = trace.get("reference_evidence", {})
        dimensions = len(selection.get("hit_dimensions", []))
        if expected.get("required_tags"):
            keys = {"styleList": "style", "Hue_category_dominant": "main_color", "Mat_category_dominant": "material"}
            dimensions = max((sum(bool(set(asset["actual"].get(keys[key], [])) & set(values))
                                  for key, values in expected["required_tags"].items())
                              for asset in selection.get("selected_assets", [])), default=0)
        reference_ok = (field_count >= expected["min_structured_fields"]
                        and (not allowed_cats or ref.get("furniture_type") in allowed_cats)
                        and dimensions >= expected["min_tag_hits"])
    return {
        "stage1_ok": targets(stage1), "stage2_ok": targets(stage2), "stage3_ok": targets(stage3),
        "semantic_ok": (targets({(room, cat) for room, cat, hits in tag_hits if len(hits) >= semantics["min_hits"]})
                        if semantics else None),
        "pictures_ok": targets(image_pairs), "reference_ok": reference_ok, "tag_hits": tag_hits, "pictures": observed,
        "status": result.get("status"), "reference": ref, "local_rules": trace.get("local_rules"),
        "trace": trace, "content": next((event.get("content") for event in reversed(events) if event["type"] == "complete"), None),
    }


def run_case(token, case):
    cid = case["case_id"]
    with httpx.Client(base_url=PROXY, timeout=120, trust_env=False) as client:
        output = {"case": cid, "turns": []}
        try:
            conv, _ = new_scene(client, token, cid)
            output["conversation"] = conv
            photos = []
            if cid.startswith("A3-"):
                for model_id in REFERENCE_IDS[int(cid[-3:]) - 1]:
                    photo = request(client, "GET", f"local-demo/thumbnail/{model_id}")
                    content_type = photo.headers["Content-Type"]
                    photos.append(("images", (model_id + (mimetypes.guess_extension(content_type) or ".jpg"),
                                              photo.content, content_type)))
            for turn in case.get("turns", [case]):
                events = send(client, conv, turn["user_input"], photos)
                entry = evaluate(client, events, turn["expected"])
                entry["input"] = turn["user_input"]
                output["turns"].append(entry)
        except Exception as exc:
            output["error"] = f"{type(exc).__name__}: {exc}"
        print(cid, [(t["stage1_ok"], t["semantic_ok"], t["stage2_ok"], t["stage3_ok"], t["pictures_ok"])
                    for t in output["turns"]], output.get("error", ""), flush=True)
        return output


def main():
    cases = load("acceptance_cases.jsonl") + load("reference_acceptance_cases.jsonl")
    cases += [{"case_id": f"D1-EXP-{i:03}", "user_input": text, "expected": {"required_focus": {room: cats}}}
              for i, (text, room, cats) in enumerate(EXPANDED, start=11)]
    if len(sys.argv) > 2:
        cases = [case for case in cases if case["case_id"] in sys.argv[2:]]
    with httpx.Client(base_url=PROXY, timeout=30, trust_env=False) as client:
        token = request(client, "POST", "users/login", json={"username": "admin", "password": "1234"}).json()["data"]["token"]
        client.headers["Authorization"] = f"Bearer {token}"
        models = request(client, "GET", "chat/models").json()
        print(models, flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        evidence = list(pool.map(lambda case: run_case(token, case), cases))
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "data" / "local-demo" / "portfolio-check.json"
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
