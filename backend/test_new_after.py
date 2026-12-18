import asyncio
import json
from pathlib import Path

from app.chat.agent.tools.style_match.stage4.write_layout import write_layout_result
from app.chat.agent.tools.style_match.stage4.build_scene import submit_build_scene_and_poll


async def main():
    base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
    after = json.loads((base / "new_after.json").read_text(encoding="utf-8"))

    print("Testing new_after.json...")
    write_res = await write_layout_result(after)
    if "error" in write_res:
        print(f"write_layout FAILED: {write_res['error']}")
        return
    layout_id = write_res["layout_id"]
    print(f"layout_id={layout_id}")

    build_res = await submit_build_scene_and_poll(layout_id)
    if "error" in build_res:
        print(f"build_scene FAILED: {build_res['error']}")
        return

    print(f"build_scene SUCCESS")
    print(f"  scene_id={build_res.get('scene_id')}")
    print(f"  viewports_count={len(build_res.get('viewports', []))}")


if __name__ == "__main__":
    asyncio.run(main())
