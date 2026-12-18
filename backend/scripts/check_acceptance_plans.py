"""Verify real acceptance-plan upload, semantic layout, local geometry and replacement."""
from io import BytesIO
import json
import re

import httpx
from PIL import Image, ImageChops


def main():
    origin = "http://127.0.0.1:5176"
    with httpx.Client(base_url=origin, timeout=90, trust_env=False) as client:
        def request(method, path, **kwargs):
            response = client.request(method, "/api/v1/" + path, **kwargs)
            response.raise_for_status()
            return response

        login = request("POST", "users/login", json={"username": "admin", "password": "1234"}).json()
        client.headers["Authorization"] = f"Bearer {login['data']['token']}"

        def start_case(name, content_type, content):
            conv = request("POST", "chat/conversations", json={"title": f"真实户型接入验证 · {name}"}).json()["id"]
            path = f"floor-plan/sessions/{conv}/"
            plan = request("POST", path + "upload-floor-plan",
                           files={"file": (name + (".jpg" if content_type == "image/jpeg" else ".png"),
                                           content, content_type)}).json()
            return conv, path, {"floor_plan_img_url": plan["floor_plan_img_url"]}

        def task(path, name, data):
            job = request("POST", path + name, json=data).json()
            return request("POST", path + name + "/poll", json={"task_id": job["task_id"]}).json()

        renders = {}
        for key, expected_rooms in [("p01", 9), ("p02", 8), ("standard", 11)]:
            photo = request("GET", f"local-demo/acceptance-floor-plan/{key}")
            conv, path, uploaded = start_case(key, photo.headers["content-type"], photo.content)
            recognition = task(path, "layout-recognition", uploaded)
            mask = client.get(recognition["result_img_url"])
            assert mask.is_success and Image.open(BytesIO(mask.content)).size == (640, 480)
            rooms = request("GET", path + "rooms").json()["rooms"]
            assert len(rooms) == expected_rooms and all(room["area"] > 0 and room["floor_plan"] for room in rooms)
            task(path, "build-scene", {"layout_id": recognition["layout_id"], "design_style": 9})
            batch = request("POST", path + "batch-render").json()["renders"]
            pictures = {room["room_id"]: room["image_url"] for room in batch if room["success"] and room["image_url"]}
            assert len(pictures) == 3, batch
            room_url = pictures["livingroom_0"]
            pixels = client.get(room_url)
            assert pixels.is_success and Image.open(BytesIO(pixels.content)).size == (960, 552)
            print(f"{key}: {len(rooms)} rooms, {len(pictures)} perspectives. {origin}{room_url}", flush=True)
            renders[key] = (conv, path, pictures, pixels.content)
        assert len({result[-1] for result in renders.values()}) == 3

        conv, path, old, before = renders["p01"]
        response = request("POST", f"chat/conversations/{conv}/messages",
                           json={"content": "只把客厅的地毯换成奶油风。其他家具不动。"})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        result = next(e["result"] for e in events if e.get("tool_name") == "style_match" and e["type"] == "tool_call_result")
        assert {(r["room_id"],r["category"]) for r in result["replacements"]} == {("livingroom_0","carpet")}, result
        updated = re.search(r"\(/api/v1/chat/images/(demo_[a-f0-9]+\.png)\)", events[-1]["content"])
        assert updated, events[-1]
        newer = client.get("/api/v1/chat/images/" + updated[1])
        newer.raise_for_status()
        diff = ImageChops.difference(Image.open(BytesIO(before)), Image.open(BytesIO(newer.content)))
        bounds = diff.getbbox()
        assert bounds and bounds[1] > 300, bounds
        bedroom = request("POST", path + "batch-render").json()["renders"]
        assert next(row["image_url"] for row in bedroom if row["room_id"] == "bedroom_0") == old["bedroom_0"]
        print(f"P01 only carpet changed; difference bounds {bounds}. {origin}{newer.request.url.path}", flush=True)

        other = Image.new("RGB", (32, 32), "white")
        buffer = BytesIO()
        other.save(buffer, "PNG")
        _, path, body = start_case("未校核户型", "image/png", buffer.getvalue())
        unknown = client.post(f"/api/v1/{path}layout-recognition", json=body)
        assert unknown.status_code == 422 and "未生成替代户型" in unknown.json()["detail"]
        print("Unknown upload refused (422), no sample substitution.", flush=True)


if __name__ == "__main__":
    main()
