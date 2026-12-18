"""End-to-end checks for product pictures and missing-photo boundaries."""
import io
import json
import re

import httpx
from PIL import Image, ImageChops


def run():
    with httpx.Client(base_url="http://127.0.0.1:5176", timeout=90, trust_env=False) as client:
        def request(method, path, **kwargs):
            response = client.request(method, f"/api/v1/{path}", **kwargs)
            response.raise_for_status()
            return response

        token = request("POST", "users/login", json={"username": "admin", "password": "1234"}).json()["data"]["token"]
        client.headers["Authorization"] = f"Bearer {token}"
        media = request("GET", "local-demo/media").json()
        assert media["archive_floor_plan"] and media["reference_images"], "Test requires the source package"
        conv = request("POST", "chat/conversations", json={"title": "商品原图验收 · 奶油风"}).json()["id"]
        floor = f"floor-plan/sessions/{conv}/"
        sample = request("GET", "local-demo/archive-floor-plan.png").content
        upload = request("POST", floor + "upload-floor-plan",
                         files={"file": ("sample.png", sample, "image/png")}).json()

        def task(name, **args):
            task_id = request("POST", floor + name, json=args).json()["task_id"]
            return request("POST", floor + name + "/poll", json={"task_id": task_id}).json()

        def room_assets():
            data = request("GET", floor + "structural-info").json()["data"]["structural_info"]
            scene = json.loads(data) if isinstance(data, str) else data
            assert scene["source"] == "archive_001469" and len(scene["rooms"]) == 7
            return {room["_id"]: [asset["_id"] for asset in room["rule_furniture"]] for room in scene["rooms"]}

        def send(text):
            stream = request("POST", f"chat/conversations/{conv}/messages", json={"content": text}).text
            return [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]

        def match(events):
            return next(event["result"] for event in events if event["type"] == "tool_call_result"
                        and event.get("tool_name") == "style_match")

        def room_preview(events):
            links = re.findall(r"!\[[^\]]+\]\((/api/v1/chat/images/demo_[a-f0-9]+\.png)\)", events[-1]["content"])
            assert len(links) == 1, events[-1]["content"]
            photo = client.get(links[0])
            photo.raise_for_status()
            with Image.open(io.BytesIO(photo.content)) as image:
                assert image.size == (1000, 668)
                return links[0], image.convert("RGB")

        layout = task("layout-recognition", floor_plan_img_url=upload["floor_plan_img_url"])
        task("build-scene", layout_id=layout["layout_id"], design_style=9)
        before = room_assets()
        intro = send('我选中了房间"bathroom_0"，查看当前效果图。')
        bath_before, _ = room_preview(intro)
        assert "卫生间" in intro[-1]["content"] and "未修改场景" in intro[-1]["content"], intro
        assert room_assets() == before

        events = send("把卫生间的浴室柜换成奶油风。")
        result = match(events)
        assert result["status"] == "success" and len(result["replacements"]) == 1, result
        product = result["replacements"][0]
        assert product["category"] == "卫浴/浴室柜" and product["room_id"] == "bathroom_0", product
        model_id = product["model_id"]
        payload = request("GET", f"vector/payload/asset/{model_id}").json()["payload"]
        assert "奶油风" in payload["styleList"] and payload["has_product_image"]
        content = events[-1]["content"]
        url = f"/api/v1/local-demo/thumbnail/{model_id}"
        assert f"[单品图]({url})" in content, content
        assert room_preview(events)[0] != bath_before
        listed_url = next(row["url"] for row in media["reference_images"] if row["url"] == url)
        photo = client.get(listed_url)
        assert photo.status_code == 200 and photo.content.startswith(b"\x89PNG\r\n\x1a\n")
        assert not any(event.get("tool_name") == "batch_render" for event in events)
        after = room_assets()
        assert after["bathroom_0"][0].endswith(f"_{model_id}.vrscene")
        assert before["bathroom_0"][0] != after["bathroom_0"][0]
        assert before["bathroom_0"][1:] == after["bathroom_0"][1:]
        assert all(before[room] == after[room] for room in before if room != "bathroom_0")

        living = '我选中了房间"livingroom_0"，查看当前效果图。'
        bedroom = '我选中了房间"bedroom_0"，查看当前效果图。'
        bedroom_before, _ = room_preview(send(bedroom))
        living_before, before_pixels = room_preview(send(living))
        carpet = send("将地毯改为奶柔风")
        result = match(carpet)
        assert result["status"] == "success" and len(result["replacements"]) == 1, result
        rug = result["replacements"][0]
        assert (rug["room_id"], rug["category"]) == ("livingroom_0", "carpet"), rug
        rug_image = client.get(f"/api/v1/local-demo/thumbnail/{rug['model_id']}")
        assert rug_image.is_success and rug_image.headers["Content-Type"].startswith("image/jpeg")
        assert "AI 生成演示图" in carpet[-1]["content"]
        living_after, after_pixels = room_preview(carpet)
        assert living_after != living_before and room_preview(send(living))[0] == living_after
        x1, y1, x2, y2 = ImageChops.difference(before_pixels, after_pixels).getbbox()
        assert 50 <= x1 < x2 <= 640 and 425 <= y1 < y2 <= 637, (x1, y1, x2, y2)
        assert room_preview(send(bedroom))[0] == bedroom_before
        assert after["livingroom_0"][0] == room_assets()["livingroom_0"][0]
        assert all(after[room] == room_assets()[room] for room in after if room != "livingroom_0")

        two = send("把客厅的沙发和地毯换成原木风。")
        assert {(r["room_id"], r["category"]) for r in match(two)["replacements"]} == {
            ("livingroom_0", "sofa"), ("livingroom_0", "carpet")
        }
        print(f"PASS: source bathroom photo {model_id}; isolated living-room rug diff {(x1, y1, x2, y2)}; "
              f"confirmed current room and unchanged bedroom; conversation {conv}")
        origin = str(client.base_url).rstrip("/")
        print(f"Before: {origin}{living_before}; After: {origin}{living_after}")


if __name__ == "__main__":
    run()
