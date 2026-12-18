"""Photorealistic 3D perspective interior renderer for local scenes.

Features:
1. Vectorized 3D ray-plane pinhole-camera interior architecture (1280×720 HD 16:9):
   - Stepped tray ceiling with warm 3000K recessed LED cove lighting
   - True 3D perspective floor ray-casting (Carrara veined marble tiles with Fresnel
     balcony reflection for living/dining/bath/kitchen; staggered natural oak planks
     with wood grain fibers for bedroom/study)
   - FeiLiu/TuoYuan-style architectural detailing: black-mullioned glass balcony
     sliding doors with sheer linen drapes, vertical oak wood slats with warm linear
     LED strips, perspective-projected TV wall & bedroom curtains, wainscoted bedroom
     headboard wall, and smooth 3D crease Ambient Occlusion (AO)
2. True 8-DOF 3D floor-plane projective homography for rugs/carpets so every rug lies
   flat in 3D perspective underneath furniture with plush rim & contact shadow
3. 2D vignette-compensated border-seeded flood-fill alpha matting with Sobel edge
   barrier so white bedsheets, ceramic toilets, grey wardrobes, and sofas extract
   cleanly without interior holes or studio backdrop halos
4. Dual-layer floor contact + soft GI cast shadows and subtle floor reflections
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

RENDER_W, RENDER_H = 1280, 720
_BASE = (RENDER_W, RENDER_H)
_ON_WALL = {"sofas_backgroundwall", "tv", "curtain"}

# Back-to-front furniture slots in 1280×720 space: (cx, baseline_y, max_w, max_h)
_SLOTS: dict[str, dict[str, tuple[int, int, int, int]]] = {
    "livingroom": {
        "sofas_backgroundwall": (955, 362, 236, 152),
        "dinning_board": (312, 474, 182, 120),
        "entrance_cabinet": (1174, 540, 146, 224),
        "lighting": (640, 206, 134, 170),
        "dinning_table": (318, 542, 232, 128),
        "chair": (272, 530, 108, 128),
        "separate_sofa": (566, 534, 182, 164),
        "local_side_table": (778, 548, 108, 116),
        "sofa": (906, 626, 472, 236),
        "tea_table": (598, 646, 286, 134),
    },
    "diningroom": {
        "dinning_board": (640, 476, 330, 175),
        "lighting": (640, 226, 152, 190),
        "chair": (495, 588, 165, 188),
        "dinning_table": (645, 622, 430, 210),
        "local_side_table": (985, 565, 132, 138),
    },
    "bedroom": {
        "lighting": (615, 206, 138, 168),
        "wardrobe": (1084, 574, 272, 404),
        "nightstand": (338, 556, 148, 138),
        "separate_sofa": (198, 620, 186, 172),
        "bed": (612, 654, 566, 330),
    },
    "other_room": {
        "lighting": (640, 214, 142, 174),
        "book_cabinet": (362, 508, 286, 358),
        "separate_sofa": (972, 584, 198, 186),
        "chair": (668, 568, 154, 188),
        "desk": (670, 628, 398, 226),
    },
    "kitchen": {
        "lighting": (640, 218, 154, 182),
    },
    "bathroom": {
        "卫浴/淋浴房": (956, 566, 296, 406),
        "卫浴/马桶": (648, 608, 204, 234),
        "卫浴/马桶套组": (648, 608, 214, 240),
        "卫浴/浴缸": (936, 606, 326, 220),
        "卫浴/浴室柜": (342, 578, 352, 296),
        "卫浴/淋浴房地垫": (918, 648, 232, 74),
    },
}

_CARPET_QUADS: dict[str, list[tuple[float, float]]] = {
    "livingroom": [(416.0, 526.0), (898.0, 526.0), (1062.0, 692.0), (284.0, 692.0)],
    "diningroom": [(392.0, 536.0), (898.0, 536.0), (1030.0, 684.0), (260.0, 684.0)],
    "bedroom": [(322.0, 542.0), (902.0, 542.0), (1022.0, 690.0), (204.0, 690.0)],
    "other_room": [(380.0, 544.0), (910.0, 544.0), (1024.0, 684.0), (268.0, 684.0)],
}

# Perspective wall quads [(tl), (tr), (br), (bl)] for architectural wall-mounted items
_LIVING_TV_WALL_QUAD = [(24.0, 198.0), (228.0, 248.0), (228.0, 536.0), (24.0, 616.0)]
_BEDROOM_CURTAIN_QUAD = [(18.0, 88.0), (222.0, 154.0), (222.0, 558.0), (18.0, 654.0)]


def _solve_homography(
    src_pts: list[tuple[float, float]],
    dst_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    a = []
    b = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        a.append([dx, dy, 1, 0, 0, 0, -sx * dx, -sx * dy])
        a.append([0, 0, 0, dx, dy, 1, -sy * dx, -sy * dy])
        b.extend([sx, sy])
    coeffs = np.linalg.solve(np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64))
    return tuple(float(v) for v in coeffs)


def _infer_room_theme(items: list[dict[str, Any]]) -> str:
    styles_blob = " ".join(
        " ".join(a.get("styleList", [])) if isinstance(a.get("styleList"), list) else str(a.get("styleList", ""))
        for a in items
    )
    if any(k in styles_blob for k in ("宋式", "新中式", "侘寂")):
        return "song_wabi"
    if any(k in styles_blob for k in ("奶油", "法式")):
        return "cream_french"
    if any(k in styles_blob for k in ("原木", "北欧")):
        return "natural_oak"
    return "modern_luxury"


@lru_cache(maxsize=24)
def _render_3d_architecture(kind: str, theme: str, room_aspect_bucket: int = 10) -> Image.Image:
    """Vectorized 3D pinhole ray-cast architectural room shell (1280×720)."""
    aspect_scale = max(0.88, min(1.14, room_aspect_bucket / 10.0))
    rw = (5.4 if kind in {"livingroom", "diningroom"} else 4.4 if kind == "bedroom" else 3.9) * aspect_scale
    rh = 2.86
    rd = 5.5 if kind in {"livingroom", "diningroom"} else 4.8

    cam_x, cam_y, cam_z = 0.0, 1.44, -0.45
    fov_y = np.deg2rad(54.0)
    tan_half = np.tan(fov_y / 2.0)
    aspect = RENDER_W / RENDER_H
    pitch = np.deg2rad(-4.2)
    cp, sp = np.cos(pitch), np.sin(pitch)

    ys = np.linspace(1.0, -1.0, RENDER_H, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, RENDER_W, dtype=np.float32)[None, :]

    dx = np.broadcast_to(xs * tan_half * aspect, (RENDER_H, RENDER_W)).copy()
    dy_raw = ys * tan_half
    dz_raw = np.ones_like(dx)
    dy = np.broadcast_to(dy_raw * cp + dz_raw * sp, (RENDER_H, RENDER_W)).copy()
    dz = np.broadcast_to(-dy_raw * sp + dz_raw * cp, (RENDER_H, RENDER_W)).copy()

    eps = 1e-5
    INF = 1e9
    t_floor = np.where(dy < -eps, (0.0 - cam_y) / np.where(dy < -eps, dy, -1.0), INF)
    t_ceil = np.where(dy > eps, (rh - cam_y) / np.where(dy > eps, dy, 1.0), INF)
    t_left = np.where(dx < -eps, (-rw / 2.0 - cam_x) / np.where(dx < -eps, dx, -1.0), INF)
    t_right = np.where(dx > eps, (rw / 2.0 - cam_x) / np.where(dx > eps, dx, 1.0), INF)
    t_back = np.where(dz > eps, (rd - cam_z) / np.where(dz > eps, dz, 1.0), INF)

    t_min = np.minimum(np.minimum(np.minimum(t_floor, t_ceil), np.minimum(t_left, t_right)), t_back)
    hx = cam_x + t_min * dx
    hy = cam_y + t_min * dy
    hz = cam_z + t_min * dz

    is_floor = np.abs(t_min - t_floor) < 1e-3
    is_ceil = np.abs(t_min - t_ceil) < 1e-3
    is_left = np.abs(t_min - t_left) < 1e-3
    is_right = np.abs(t_min - t_right) < 1e-3
    is_back = ~(is_floor | is_ceil | is_left | is_right)

    if theme == "cream_french":
        wall_base = np.array([239.0, 232.0, 220.0], dtype=np.float32)
        accent_wall = np.array([198.0, 152.0, 122.0], dtype=np.float32)
        wood_tone = np.array([204.0, 173.0, 136.0], dtype=np.float32)
        marble_base = np.array([232.0, 227.0, 218.0], dtype=np.float32)
    elif theme == "song_wabi":
        wall_base = np.array([229.0, 223.0, 213.0], dtype=np.float32)
        accent_wall = np.array([172.0, 123.0, 93.0], dtype=np.float32)
        wood_tone = np.array([176.0, 143.0, 110.0], dtype=np.float32)
        marble_base = np.array([224.0, 216.0, 204.0], dtype=np.float32)
    elif theme == "natural_oak":
        wall_base = np.array([236.0, 232.0, 224.0], dtype=np.float32)
        accent_wall = np.array([196.0, 160.0, 120.0], dtype=np.float32)
        wood_tone = np.array([198.0, 161.0, 118.0], dtype=np.float32)
        marble_base = np.array([225.0, 221.0, 213.0], dtype=np.float32)
    else:
        wall_base = np.array([223.0, 218.0, 210.0], dtype=np.float32)
        accent_wall = np.array([178.0, 148.0, 106.0], dtype=np.float32)
        wood_tone = np.array([182.0, 146.0, 108.0], dtype=np.float32)
        marble_base = np.array([209.0, 208.0, 206.0], dtype=np.float32)

    if kind == "bathroom":
        wall_base = np.array([221.0, 223.0, 220.0], dtype=np.float32)
        marble_base = np.array([204.0, 207.0, 204.0], dtype=np.float32)

    rgb = np.zeros((RENDER_H, RENDER_W, 3), dtype=np.float32)

    # 1. Ceiling + warm 3000K recessed LED cove
    ceil_rgb = np.array([238.0, 234.0, 226.0], dtype=np.float32)
    cove_dx = np.abs(np.abs(hx) - (rw / 2.0 - 0.45))
    cove_dz = np.abs(hz - (rd - 0.55))
    cove_d = np.minimum(cove_dx, cove_dz)
    in_tray = (np.abs(hx) < (rw / 2.0 - 0.45)) & (hz > 0.4) & (hz < (rd - 0.55))
    cove_glow = np.exp(-cove_d / 0.24)[:, :, None] * np.array([34.0, 24.0, 10.0], dtype=np.float32)
    ceil_col = ceil_rgb[None, None, :] + cove_glow - np.where(in_tray[:, :, None], 8.0, 0.0)
    rgb = np.where(is_ceil[:, :, None], ceil_col, rgb)

    # 2. Walls + ceiling cove warm spill
    wall_cove_spill = np.exp(-(rh - np.clip(hy, 0.0, rh)) / 0.42)[:, :, None] * np.array([20.0, 13.0, 4.0], dtype=np.float32)
    back_col = wall_base[None, None, :] * 0.94 + wall_cove_spill
    left_col = wall_base[None, None, :] * 0.91 + wall_cove_spill
    right_col = wall_base[None, None, :] * 0.97 + wall_cove_spill

    if kind in {"livingroom", "diningroom"}:
        door_w = rw * 0.56
        door_h = rh * 0.81
        in_door = is_back & (np.abs(hx) <= door_w / 2.0) & (hy >= 0.04) & (hy <= door_h)
        u_door = (hx + door_w / 2.0) / max(0.1, door_w)
        v_door = np.clip(hy / door_h, 0.0, 1.0)
        sky = (
            np.array([196.0, 208.0, 206.0], dtype=np.float32)[None, None, :] * (0.56 + 0.44 * v_door[:, :, None])
            + np.array([26.0, 42.0, 24.0], dtype=np.float32)[None, None, :] * np.exp(-((v_door[:, :, None] - 0.34) / 0.18) ** 2)
        )
        sheer_fold = 0.5 + 0.5 * np.sin(u_door * 46.0)
        sheer_alpha = np.where(np.abs(u_door - 0.48) < 0.06, 0.16, 0.75 + 0.10 * sheer_fold)
        sheer_col = np.array([238.0, 238.0, 236.0], dtype=np.float32)[None, None, :] * (0.93 + 0.07 * sheer_fold[:, :, None])
        glass_rgb = sky * (1.0 - sheer_alpha[:, :, None]) + sheer_col * sheer_alpha[:, :, None]

        border_frame = (
            (np.abs(np.abs(hx) - door_w / 2.0) < 0.045)
            | (np.abs(hy - door_h) < 0.045)
            | (hy < 0.075)
        )
        grid_v = np.min(np.abs(u_door[:, :, None] - np.linspace(0.0, 1.0, 7, dtype=np.float32)[None, None, :]), axis=2) < 0.0065
        grid_h = np.min(np.abs(v_door[:, :, None] - np.linspace(0.0, 1.0, 5, dtype=np.float32)[None, None, :]), axis=2) < 0.0075
        mullion = in_door & (border_frame | grid_v | grid_h)
        back_col = np.where(in_door[:, :, None], glass_rgb, back_col)
        back_col = np.where(mullion[:, :, None], np.array([30.0, 32.0, 34.0], dtype=np.float32)[None, None, :], back_col)

        # Right wall: Visible warm oak wood-slat grille (木格栅) + vertical warm LED strip (matching 01_核心效果图_01..03)
        in_slats = is_right & (hz < 3.15)
        slat_wave = 0.5 + 0.5 * np.sin(hz * 74.0)
        slat_rgb = accent_wall[None, None, :] * (0.74 + 0.26 * slat_wave[:, :, None])
        led_strip1 = is_right & (np.abs(hz - 3.17) < 0.024) & (hy < rh - 0.05)
        led_strip2 = is_right & (np.abs(hz - 4.45) < 0.020) & (hy < rh - 0.05)
        led_halo = is_right[:, :, None] * (
            np.exp(-np.abs(hz - 3.17) / 0.18)[:, :, None] + 0.7 * np.exp(-np.abs(hz - 4.45) / 0.15)[:, :, None]
        ) * np.array([44.0, 31.0, 12.0], dtype=np.float32)
        right_col = right_col + led_halo
        right_col = np.where(in_slats[:, :, None], slat_rgb, right_col)
        right_col = np.where((led_strip1 | led_strip2)[:, :, None], np.array([255.0, 245.0, 216.0], dtype=np.float32), right_col)

        # Left wall: Recessed architectural TV wall panel + warm linear hearth glow
        in_tv_panel = is_left & (hz > 1.25) & (hz < 4.35) & (hy > 0.35) & (hy < 2.48)
        panel_glow = is_left[:, :, None] * np.exp(-np.abs(hy - 0.38) / 0.15)[:, :, None] * (
            ((hz > 1.25) & (hz < 4.35))[:, :, None]
        ) * np.array([48.0, 30.0, 10.0], dtype=np.float32)
        left_col = np.where(in_tv_panel[:, :, None], wall_base[None, None, :] * 1.04, left_col + panel_glow)

    elif kind == "bedroom":
        is_lower_wainscot = is_back & (hy < 1.14)
        is_accent_band = is_back & (hx < -0.52)
        if theme == "song_wabi":
            back_col = np.where(is_accent_band[:, :, None], accent_wall[None, None, :], back_col)
        else:
            back_col = np.where(is_lower_wainscot[:, :, None], accent_wall[None, None, :], back_col)
        for frame_cx in (-1.25, 0.0, 1.25):
            on_molding_v = is_back & (np.abs(np.abs(hx - frame_cx) - 0.48) < 0.016) & (hy > 1.24) & (hy < 2.46)
            on_molding_h = is_back & (np.abs(hx - frame_cx) <= 0.49) & (
                (np.abs(hy - 1.24) < 0.016) | (np.abs(hy - 2.46) < 0.016)
            )
            back_col = np.where((on_molding_v | on_molding_h)[:, :, None], back_col * 1.05, back_col)
        in_win = is_left & (hz > 1.50) & (hz < 3.45) & (hy > 0.34) & (hy < 2.45)
        win_col = np.array([247.0, 245.0, 238.0], dtype=np.float32)[None, None, :]
        win_frame = in_win & ((np.abs(hz - 2.48) < 0.026) | (np.abs(hy - 1.45) < 0.026))
        left_col = np.where(in_win[:, :, None], win_col, left_col)
        left_col = np.where(win_frame[:, :, None], np.array([76.0, 72.0, 68.0], dtype=np.float32), left_col)

    elif kind == "bathroom":
        back_grout = ((np.abs((hx * 1.6) - np.round(hx * 1.6)) < 0.008) | (np.abs((hy * 1.2) - np.round(hy * 1.2)) < 0.008))
        back_col = np.where((is_back & back_grout)[:, :, None], back_col * 0.91, back_col)
        mirror_halo = is_back[:, :, None] * np.exp(-(((hx + 0.95) / 0.55) ** 2 + ((hy - 1.55) / 0.50) ** 2))[:, :, None]
        back_col = back_col + mirror_halo * np.array([28.0, 25.0, 18.0], dtype=np.float32)

    else:
        in_win = is_right & (hz > 1.4) & (hz < 3.4) & (hy > 0.72) & (hy < 2.38)
        u_w = (hz - 1.4) / 2.0
        win_rgb = np.array([234.0, 239.0, 237.0], dtype=np.float32)[None, None, :] * (0.94 + 0.06 * np.sin(u_w * 32.0)[:, :, None])
        win_frame = in_win & ((np.abs(hz - 2.4) < 0.03) | (np.abs(hy - 1.55) < 0.03))
        right_col = np.where(in_win[:, :, None], win_rgb, right_col)
        right_col = np.where(win_frame[:, :, None], np.array([248.0, 245.0, 238.0], dtype=np.float32), right_col)

    baseboard = (is_back | is_left | is_right) & (hy < 0.085)
    base_rgb = np.array([235.0, 230.0, 222.0], dtype=np.float32)[None, None, :]

    rgb = np.where(is_back[:, :, None], back_col, rgb)
    rgb = np.where(is_left[:, :, None], left_col, rgb)
    rgb = np.where(is_right[:, :, None], right_col, rgb)
    rgb = np.where(baseboard[:, :, None], base_rgb, rgb)

    # 3. Floor
    use_wood_floor = kind in {"bedroom", "other_room"} or (theme == "natural_oak" and kind != "bathroom")
    if use_wood_floor:
        plank_w = 0.20
        plank_l = 1.35
        col_idx = np.floor(hx / plank_w)
        z_shifted = hz + (np.mod(col_idx, 2.0) * (plank_l * 0.5))
        seam_x = np.abs((hx / plank_w) - np.round(hx / plank_w)) < 0.018
        seam_z = np.abs((z_shifted / plank_l) - np.round(z_shifted / plank_l)) < 0.008
        plank_hash = np.sin(col_idx * 12.73 + np.floor(z_shifted / plank_l) * 7.19)
        grain = 0.5 * np.sin(hz * 29.0 + hx * 4.5 + plank_hash * 3.0) + 0.3 * np.sin(hz * 67.0 - hx * 8.0)
        floor_col = wood_tone[None, None, :] * (1.0 + 0.045 * plank_hash[:, :, None] + 0.025 * grain[:, :, None])
        floor_col = np.where((seam_x | seam_z)[:, :, None], floor_col * 0.84, floor_col)
        sun_patch = np.exp(-(((hx + 0.9) / 1.8) ** 2 + ((hz - 2.6) / 1.9) ** 2))[:, :, None]
        floor_col = floor_col + sun_patch * np.array([22.0, 17.0, 10.0], dtype=np.float32)
    else:
        tile_s = 0.85
        grout_x = np.abs((hx / tile_s) - np.round(hx / tile_s)) < 0.007
        grout_z = np.abs((hz / tile_s) - np.round(hz / tile_s)) < 0.007
        vein_phase = np.sin(hx * 2.4 + hz * 1.9 + 0.8 * np.sin(hx * 5.1 - hz * 3.7))
        vein = np.exp(-((np.abs(vein_phase)) / 0.14) ** 1.4)
        floor_col = marble_base[None, None, :] * (1.0 - 0.055 * vein[:, :, None])
        floor_col = np.where((grout_x | grout_z)[:, :, None], floor_col * 0.89, floor_col)
        if kind in {"livingroom", "diningroom"}:
            in_refl_x = np.exp(-((hx / (rw * 0.30)) ** 4))
            in_refl_z = np.exp(-((rd - hz) / 3.4))
            mullion_refl = 0.85 + 0.15 * np.cos(hx * 9.5)
            refl = (in_refl_x * in_refl_z * mullion_refl)[:, :, None] * np.array([28.0, 30.0, 31.0], dtype=np.float32)
            floor_col = floor_col + refl

    rgb = np.where(is_floor[:, :, None], floor_col, rgb)

    if kind == "kitchen":
        in_counter = is_back & (np.abs(hx) < 1.55) & (hy < 0.90)
        in_upper = is_back & (np.abs(hx) < 1.55) & (hy > 1.52) & (hy < 2.38)
        under_led = is_back[:, :, None] * (np.abs(hx) < 1.55)[:, :, None] * np.exp(-np.abs(hy - 1.50) / 0.14)[:, :, None]
        cab_door_seam = np.abs((hx / 0.52) - np.round(hx / 0.52)) < 0.012
        cab_col = np.where(cab_door_seam[:, :, None], wood_tone * 0.84, wood_tone * 0.98)
        rgb = np.where(in_counter[:, :, None], cab_col, rgb)
        rgb = np.where(in_upper[:, :, None], np.array([236.0, 232.0, 224.0], dtype=np.float32), rgb + under_led * np.array([34.0, 25.0, 12.0], dtype=np.float32))

    # 4. Crease Ambient Occlusion
    d_wall_x = np.minimum(np.abs(hx + rw / 2.0), np.abs(hx - rw / 2.0))
    d_wall_z = np.abs(rd - hz)
    d_y = np.minimum(np.abs(hy), np.abs(rh - hy))
    crease = np.minimum(
        np.maximum(d_wall_x, d_wall_z),
        np.minimum(np.maximum(d_wall_x, d_y), np.maximum(d_wall_z, d_y)),
    )
    ao = 1.0 - 0.22 * np.exp(-crease / 0.28)
    vignette = 1.0 - 0.06 * (xs ** 2 + (ys * 0.8) ** 2)
    rgb = np.clip(rgb * ao[:, :, None] * vignette[:, :, None], 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB")


@lru_cache(maxsize=256)
def _clean_product_cutout(path: Path, mtime: int) -> Image.Image | None:
    """Local-continuity border region growing + main-component isolation matting.

    1. Sweeps smooth studio cycloramas & vignettes cleanly via neighbor step continuity
       (|px(n) - px(c)| < 3.8) without leaking across structural edges into cream fabrics.
    2. Removes disconnected floating studio islands so bounding boxes wrap tightly around
       the true 3D furniture product (essential for wide VR renders like bathroom fixtures).
    """
    with Image.open(path) as src:
        image = src.convert("RGBA")
        image.thumbnail((560, 560), Image.Resampling.LANCZOS)

    alpha = image.getchannel("A")
    if alpha.getextrema()[0] < 230:
        box = alpha.getbbox()
        return image.crop(box) if box else None

    w, h = image.size
    px = np.asarray(image.convert("RGB"), dtype=np.float32)

    band = max(3, w // 42)
    left = np.median(px[:, :band, :], axis=1)
    right = np.median(px[:, -band:, :], axis=1)
    t_x = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
    bg_lr = left[:, None, :] * (1.0 - t_x) + right[:, None, :] * t_x

    top_row = np.median(px[:band, :, :], axis=0)
    top_im = (
        Image.fromarray(np.clip(top_row[None, :, :], 0, 255).astype(np.uint8))
        .resize((12, 1), Image.Resampling.BILINEAR)
        .resize((w, 1), Image.Resampling.BILINEAR)
    )
    top_smooth = np.asarray(top_im, dtype=np.float32)[0]
    horiz_vignette = (top_smooth - bg_lr[0, :, :])[None, :, :] * (
        1.0 - 0.35 * np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    )
    bg = bg_lr + horiz_vignette

    diff = px - bg
    euclid = np.sqrt(np.sum(diff * diff, axis=2))
    px_chroma = np.max(px, axis=2) - np.min(px, axis=2)
    bg_chroma = np.max(bg, axis=2) - np.min(bg, axis=2)
    px_lum = np.mean(px, axis=2)
    bg_lum = np.maximum(1.0, np.mean(bg, axis=2))
    lum_ratio = px_lum / bg_lum
    y_norm = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]

    gx = np.zeros_like(px_lum)
    gy = np.zeros_like(px_lum)
    gx[:, 1:-1] = np.abs(px_lum[:, 2:] - px_lum[:, :-2]) * 0.5
    gy[1:-1, :] = np.abs(px_lum[2:, :] - px_lum[:-2, :]) * 0.5
    grad = np.hypot(gx, gy)

    # Precompute neighbor RGB step distances so smooth studio gradients traverse effortlessly
    # while crisp cream-on-cream or grey-on-grey product seams block traversal!
    step_up = np.zeros((h, w), dtype=np.float32)
    step_dn = np.zeros((h, w), dtype=np.float32)
    step_lt = np.zeros((h, w), dtype=np.float32)
    step_rt = np.zeros((h, w), dtype=np.float32)
    step_up[1:, :] = np.sqrt(np.sum((px[1:, :] - px[:-1, :]) ** 2, axis=2))
    step_dn[:-1, :] = step_up[1:, :]
    step_lt[:, 1:] = np.sqrt(np.sum((px[:, 1:] - px[:, :-1]) ** 2, axis=2))
    step_rt[:, :-1] = step_lt[:, 1:]

    is_soft_floor_shadow = (
        (y_norm > 0.67)
        & (lum_ratio > 0.40)
        & (lum_ratio < 1.02)
        & (np.abs(px_chroma - bg_chroma) < 9.5)
        & (grad < 8.6)
    )
    # Strict direct match OR smooth studio gradient within neutral backdrop envelope
    can_enter = (
        ((euclid < 17.5) & (grad < 5.6))
        | ((euclid < 42.0) & (np.abs(px_chroma - bg_chroma) < 9.0) & (grad < 4.0))
        | is_soft_floor_shadow
    )

    ext = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    seed_ok = euclid < 32.0
    for x in range(w):
        if seed_ok[0, x]:
            ext[0, x] = True
            q.append((0, x))
        if seed_ok[h - 1, x]:
            ext[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(1, h - 1):
        if seed_ok[y, 0]:
            ext[y, 0] = True
            q.append((y, 0))
        if seed_ok[y, w - 1]:
            ext[y, w - 1] = True
            q.append((y, w - 1))

    step_lim = 4.4
    while q:
        cy, cx = q.popleft()
        if cy > 0 and not ext[cy - 1, cx] and can_enter[cy - 1, cx] and (step_up[cy, cx] < step_lim or euclid[cy - 1, cx] < 15.0 or is_soft_floor_shadow[cy - 1, cx]):
            ext[cy - 1, cx] = True
            q.append((cy - 1, cx))
        if cy + 1 < h and not ext[cy + 1, cx] and can_enter[cy + 1, cx] and (step_dn[cy, cx] < step_lim or euclid[cy + 1, cx] < 15.0 or is_soft_floor_shadow[cy + 1, cx]):
            ext[cy + 1, cx] = True
            q.append((cy + 1, cx))
        if cx > 0 and not ext[cy, cx - 1] and can_enter[cy, cx - 1] and (step_lt[cy, cx] < step_lim or euclid[cy, cx - 1] < 15.0 or is_soft_floor_shadow[cy, cx - 1]):
            ext[cy, cx - 1] = True
            q.append((cy, cx - 1))
        if cx + 1 < w and not ext[cy, cx + 1] and can_enter[cy, cx + 1] and (step_rt[cy, cx] < step_lim or euclid[cy, cx + 1] < 15.0 or is_soft_floor_shadow[cy, cx + 1]):
            ext[cy, cx + 1] = True
            q.append((cy, cx + 1))

    fg = ~ext
    # Isolate real foreground components (discard disconnected studio wall islands!)
    vis = np.zeros((h, w), dtype=bool)
    comps: list[tuple[float, list[tuple[int, int]]]] = []
    cx_mid, cy_mid = w * 0.5, h * 0.52
    for y in range(h):
        xs_row = np.where(fg[y] & (~vis[y]))[0]
        for x0_i in xs_row:
            x = int(x0_i)
            if vis[y, x]:
                continue
            cq = deque([(y, x)])
            vis[y, x] = True
            pts: list[tuple[int, int]] = []
            sum_x = 0.0
            sum_y = 0.0
            touches_border = False
            while cq:
                py_i, px_i = cq.popleft()
                pts.append((py_i, px_i))
                sum_x += px_i
                sum_y += py_i
                if px_i == 0 or px_i == w - 1 or py_i == h - 1:
                    touches_border = True
                if py_i > 0 and fg[py_i - 1, px_i] and not vis[py_i - 1, px_i]:
                    vis[py_i - 1, px_i] = True
                    cq.append((py_i - 1, px_i))
                if py_i + 1 < h and fg[py_i + 1, px_i] and not vis[py_i + 1, px_i]:
                    vis[py_i + 1, px_i] = True
                    cq.append((py_i + 1, px_i))
                if px_i > 0 and fg[py_i, px_i - 1] and not vis[py_i, px_i - 1]:
                    vis[py_i, px_i - 1] = True
                    cq.append((py_i, px_i - 1))
                if px_i + 1 < w and fg[py_i, px_i + 1] and not vis[py_i, px_i + 1]:
                    vis[py_i, px_i + 1] = True
                    cq.append((py_i, px_i + 1))
            area = len(pts)
            if area < 45:
                continue
            mx, my = sum_x / area, sum_y / area
            center_dist = np.hypot((mx - cx_mid) / w, (my - cy_mid) / h)
            # Penalize peripheral wall artifacts that touch left/right/bottom borders
            border_pen = 0.25 if touches_border else 1.0
            score = area * border_pen / (0.35 + center_dist)
            comps.append((score, pts))

    if not comps:
        return None
    comps.sort(key=lambda item: -item[0])
    top_score = comps[0][0]
    clean_fg = np.zeros((h, w), dtype=bool)
    # Keep primary product component + secondary attached parts (e.g. wall mirror above vanity!)
    for score, pts in comps:
        if score >= top_score * 0.14:
            ys_c = [p[0] for p in pts]
            xs_c = [p[1] for p in pts]
            clean_fg[ys_c, xs_c] = True

    fg_ratio = float(np.count_nonzero(clean_fg)) / (w * h)
    if fg_ratio < 0.012 or fg_ratio > 0.94:
        return None

    mask_im = Image.fromarray((clean_fg.astype(np.uint8)) * 255, mode="L").filter(ImageFilter.MedianFilter(3))
    box = mask_im.getbbox()
    if not box:
        return None
    feathered = mask_im.filter(ImageFilter.GaussianBlur(0.8))
    out = image.copy()
    out.putalpha(feathered)
    return out.crop(box)


def _palette_rgb(asset: dict[str, Any], default: tuple[int, int, int] = (206, 194, 178)) -> tuple[int, int, int]:
    hue = str(asset.get("Hue_category_dominant", ""))
    hue_map = {
        "White_Cream": (236, 228, 214),
        "White": (242, 240, 236),
        "Beige_Taupe": (208, 192, 170),
        "Brown": (162, 118, 78),
        "Grey": (148, 148, 148),
        "Neutral": (168, 158, 146),
        "Black": (56, 56, 58),
        "Blue": (124, 148, 172),
        "Green": (126, 144, 118),
    }
    if hue in hue_map:
        return hue_map[hue]
    raw_col = asset.get("demo_color", "")
    if isinstance(raw_col, (tuple, list)) and len(raw_col) >= 3:
        return tuple(int(v) for v in raw_col[:3])
    if isinstance(raw_col, str) and raw_col.startswith("#") and len(raw_col) == 7 and raw_col != "#8795a6":
        return (int(raw_col[1:3], 16), int(raw_col[3:5], 16), int(raw_col[5:7], 16))
    return default


def _composite_tv_wall_3d(scene: Image.Image, asset: dict[str, Any]) -> None:
    """Project a 3D perspective OLED TV + low floating media console onto the living room left wall."""
    tw, th = 360, 320
    panel = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    draw = ImageDraw.Draw(panel)
    console_rgb = _palette_rgb(asset, (186, 154, 116))
    dark_console = tuple(max(0, int(c * 0.78)) for c in console_rgb)

    # Wall-mounted 75" dark glass TV with subtle balcony reflection
    draw.rounded_rectangle((26, 18, tw - 30, 196), radius=5, fill=(20, 22, 25, 255), outline=(56, 58, 62, 255), width=3)
    draw.polygon([(34, 24), (tw // 2 + 20, 24), (tw // 3 + 10, 190), (34, 190)], fill=(48, 54, 58, 128))
    # Subtle warm fireplace / LED strip below TV
    draw.rectangle((42, 228, tw - 48, 236), fill=(255, 196, 108, 220))
    # Low architectural media console cabinet
    draw.rectangle((10, 244, tw - 12, 304), fill=(*console_rgb, 255), outline=(*dark_console, 255), width=2)
    for sx in (tw // 3, (tw * 2) // 3):
        draw.line((sx, 248, sx, 300), fill=(*dark_console, 255), width=2)

    src_pts = [(0.0, 0.0), (float(tw), 0.0), (float(tw), float(th)), (0.0, float(th))]
    coeffs = _solve_homography(src_pts, _LIVING_TV_WALL_QUAD)
    warped = panel.transform(_BASE, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)

    shadow = Image.new("RGBA", _BASE, (20, 16, 12, 0))
    shadow.putalpha(warped.getchannel("A").filter(ImageFilter.GaussianBlur(7)).point(lambda p: int(p * 0.42)))
    scene.alpha_composite(shadow, (4, 6))
    scene.alpha_composite(warped, (0, 0))


def _composite_curtain_3d(scene: Image.Image, kind: str, asset: dict[str, Any]) -> None:
    """Project floor-to-ceiling pleated linen drapery + sheer curtain onto the bedroom window wall."""
    if kind != "bedroom":
        return
    cw, ch = 300, 460
    base = _palette_rgb(asset, (232, 224, 210))
    # Keep bedroom curtains soft warm neutral even if default Grey (#8795a6) was selected
    if base == (148, 148, 148):
        base = (214, 208, 198)

    xs = np.linspace(0.0, 1.0, cw, dtype=np.float32)[None, :]
    ys = np.linspace(0.0, 1.0, ch, dtype=np.float32)[:, None]
    fold = 0.84 + 0.16 * np.sin(xs * 52.0)
    light_falloff = 1.04 - 0.10 * ys
    arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    for c_i in range(3):
        val = base[c_i] * fold * light_falloff
        # Sheer center lets bright daylight glow through
        center_sheer = (xs >= 0.27) & (xs <= 0.73)
        val = np.where(center_sheer, 246.0 * (0.94 + 0.06 * np.sin(xs * 68.0)), val)
        arr[:, :, c_i] = np.clip(val, 0, 255).astype(np.uint8)
    alpha = np.where((xs < 0.27) | (xs > 0.73), 242, 138)
    arr[:, :, 3] = np.broadcast_to(alpha.astype(np.uint8), (ch, cw))
    drape = Image.fromarray(arr, mode="RGBA")

    src_pts = [(0.0, 0.0), (float(cw), 0.0), (float(cw), float(ch)), (0.0, float(ch))]
    coeffs = _solve_homography(src_pts, _BEDROOM_CURTAIN_QUAD)
    warped = drape.transform(_BASE, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    scene.alpha_composite(warped, (0, 0))


def _shaded_3d_furniture_fallback(asset: dict[str, Any], width: int, height: int) -> Image.Image:
    base = _palette_rgb(asset, (206, 194, 178))
    top_col = tuple(min(255, int(c * 1.12)) for c in base)
    front_col = base
    side_col = tuple(max(0, int(c * 0.80)) for c in base)
    leg_col = (86, 68, 52, 255)

    cat = asset.get("category", "")
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    if cat == "sofas_backgroundwall":
        draw.rounded_rectangle((2, 2, width - 3, height - 3), radius=3, fill=(*front_col, 240), outline=(148, 126, 98, 255), width=3)
        draw.rectangle((14, 14, width // 2 - 4, height - 14), fill=(*side_col, 220))
        draw.rectangle((width // 2 + 4, 14, width - 14, height - 14), fill=(*top_col, 220))
        return canvas

    if cat in {"wardrobe", "entrance_cabinet", "dinning_board", "book_cabinet", "nightstand"}:
        d_off = max(10, width // 11)
        draw.polygon([(2, 12), (d_off, 2), (d_off, height - 16), (2, height - 6)], fill=(*side_col, 255))
        draw.polygon([(2, 12), (d_off, 2), (width - 2, 2), (width - d_off, 12)], fill=(*top_col, 255))
        draw.rectangle((d_off, 2, width - 2, height - 10), fill=(*front_col, 255), outline=(*side_col, 255), width=2)
        doors = 3 if width > 180 else 2
        span = (width - 2 - d_off) / doors
        for i in range(1, doors):
            sx = round(d_off + i * span)
            draw.line((sx, 6, sx, height - 14), fill=(*side_col, 255), width=2)
        return canvas

    draw.rounded_rectangle((10, height // 4, width - 10, height - 18), radius=12, fill=(*top_col, 255), outline=(*side_col, 255), width=2)
    draw.rounded_rectangle((4, height // 2, width - 4, height - 14), radius=10, fill=(*front_col, 255), outline=(*side_col, 255), width=2)
    for lx in (18, width - 24):
        draw.rectangle((lx, height - 15, lx + 6, height - 2), fill=leg_col)
    return canvas


def _extract_rug_texture(asset: dict[str, Any], photo: Path | None) -> Image.Image:
    """Extract pure interior woven rug fibers (512×360) with zero studio border bleed."""
    tex_w, tex_h = 512, 360
    is_oval = False
    if photo and photo.is_file():
        if photo.stem == "910000000006":
            is_oval = True
        with Image.open(photo) as src:
            rgb = src.convert("RGB")
            w, h = rgb.size
            if w > h * 1.45:
                crop = rgb.crop((round(w * 0.36), round(h * 0.78), round(w * 0.64), round(h * 0.96)))
                tex = crop.resize((tex_w, tex_h), Image.Resampling.BICUBIC)
            else:
                # Crop strictly inside the rug boundaries of the studio contact-sheet cell
                inner = rgb.crop((round(w * 0.16), round(h * 0.23), round(w * 0.84), round(h * 0.77)))
                tex = inner.resize((tex_w, tex_h), Image.Resampling.LANCZOS)
    else:
        base = np.array(_palette_rgb(asset, (152, 146, 138)), dtype=np.float32)
        rng = np.random.default_rng(abs(hash(str(asset.get("modelID", "")))) % (2 ** 31))
        weave = rng.normal(0.0, 4.5, size=(tex_h, tex_w, 1)).astype(np.float32)
        ys = np.linspace(0, 1, tex_h, dtype=np.float32)[:, None, None]
        xs = np.linspace(0, 1, tex_w, dtype=np.float32)[None, :, None]
        rib = 3.0 * np.sin(ys * 180.0) + 2.0 * np.sin(xs * 220.0)
        arr = np.clip(base[None, None, :] + weave + rib, 0, 255).astype(np.uint8)
        tex = Image.fromarray(arr, mode="RGB")

    rgba = tex.convert("RGBA")
    mask = Image.new("L", (tex_w, tex_h), 0)
    mdraw = ImageDraw.Draw(mask)
    if is_oval or "圆" in str(asset.get("modelName", "")):
        mdraw.ellipse((6, 6, tex_w - 7, tex_h - 7), fill=255)
    else:
        mdraw.rounded_rectangle((4, 4, tex_w - 5, tex_h - 5), radius=8, fill=255)
        rdraw = ImageDraw.Draw(rgba)
        rdraw.rounded_rectangle((5, 5, tex_w - 6, tex_h - 6), radius=8, outline=(110, 102, 92, 120), width=3)
    rgba.putalpha(mask.filter(ImageFilter.GaussianBlur(0.8)))
    return rgba


def _composite_carpet_3d(scene: Image.Image, kind: str, asset: dict[str, Any], photo: Path | None) -> None:
    quad = _CARPET_QUADS.get(kind)
    if not quad:
        return
    tex = _extract_rug_texture(asset, photo)
    tw, th = tex.size
    src_corners = [(0.0, 0.0), (float(tw), 0.0), (float(tw), float(th)), (0.0, float(th))]
    coeffs = _solve_homography(src_corners, quad)
    warped = tex.transform(_BASE, Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)

    w_arr = np.asarray(warped, dtype=np.float32)
    y_grad = np.linspace(0.90, 1.03, RENDER_H, dtype=np.float32)[:, None, None]
    w_arr[:, :, :3] = np.clip(w_arr[:, :, :3] * y_grad, 0.0, 255.0)
    warped_lit = Image.fromarray(w_arr.astype(np.uint8), mode="RGBA")

    alpha = warped_lit.getchannel("A")
    shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(5))
    shadow = Image.new("RGBA", _BASE, (28, 22, 16, 0))
    shadow.putalpha(shadow_alpha.point(lambda p: min(135, int(p * 0.52))))
    scene.alpha_composite(shadow, (0, 4))

    rim = Image.new("RGBA", _BASE, (78, 70, 62, 0))
    rim.putalpha(alpha.point(lambda p: min(210, int(p * 0.82))))
    scene.alpha_composite(rim, (0, 2))
    scene.alpha_composite(warped_lit, (0, 0))


def _composite_furniture_with_pbr_shadow(
    scene: Image.Image,
    figure: Image.Image,
    center_x: int,
    bottom_y: int,
    on_wall: bool,
    is_ceiling_light: bool,
) -> None:
    fw, fh = figure.size
    x0 = center_x - fw // 2
    y0 = bottom_y - fh

    if not on_wall and not is_ceiling_light:
        refl_h = min(fh, max(24, fh // 2))
        bottom_strip = figure.crop((0, fh - refl_h, fw, fh)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        refl_blurred = bottom_strip.filter(ImageFilter.GaussianBlur(3.5))
        r_arr = np.asarray(refl_blurred, dtype=np.float32).copy()
        fade = np.linspace(0.15, 0.0, refl_h, dtype=np.float32)[:, None]
        r_arr[:, :, 3] = r_arr[:, :, 3] * fade
        refl_im = Image.fromarray(r_arr.astype(np.uint8), mode="RGBA")
        ry = min(RENDER_H - 1, bottom_y - 4)
        if ry < RENDER_H:
            crop_h = min(refl_h, RENDER_H - ry)
            if crop_h > 2:
                scene.alpha_composite(refl_im.crop((0, 0, fw, crop_h)), (max(0, min(RENDER_W - fw, x0)), ry))

        gi_w, gi_h = fw + 56, 52
        gi_shadow = Image.new("RGBA", (gi_w, gi_h), (0, 0, 0, 0))
        ImageDraw.Draw(gi_shadow).ellipse((12, 12, gi_w - 12, gi_h - 10), fill=(32, 24, 16, 88))
        gi_shadow = gi_shadow.filter(ImageFilter.GaussianBlur(12))
        sx_gi = max(0, min(RENDER_W - gi_w, center_x - gi_w // 2))
        sy_gi = max(0, min(RENDER_H - gi_h, bottom_y - 26))
        scene.alpha_composite(gi_shadow, (sx_gi, sy_gi))

        ct_w, ct_h = fw + 16, 20
        ct_shadow = Image.new("RGBA", (ct_w, ct_h), (0, 0, 0, 0))
        ImageDraw.Draw(ct_shadow).ellipse((8, 4, ct_w - 8, ct_h - 4), fill=(20, 15, 10, 138))
        ct_shadow = ct_shadow.filter(ImageFilter.GaussianBlur(3.2))
        sx_ct = max(0, min(RENDER_W - ct_w, center_x - ct_w // 2))
        sy_ct = max(0, min(RENDER_H - ct_h, bottom_y - 11))
        scene.alpha_composite(ct_shadow, (sx_ct, sy_ct))
    elif on_wall:
        ws = Image.new("RGBA", (fw + 20, fh + 20), (0, 0, 0, 0))
        ws.paste((24, 18, 14, 72), (10, 10, 10 + fw, 10 + fh), figure.getchannel("A"))
        ws = ws.filter(ImageFilter.GaussianBlur(6))
        scene.alpha_composite(ws, (max(0, x0 - 6), max(0, y0 - 4)))

    graded = ImageEnhance.Contrast(figure).enhance(1.03)
    px0 = max(0, min(RENDER_W - fw, x0))
    py0 = max(0, min(RENDER_H - fh, y0))
    scene.alpha_composite(graded, (px0, py0))


def _resolve_furniture_photo(
    asset: dict[str, Any],
    cat: str,
    by_path: dict[str, dict[str, Any]],
    thumbnails: dict[str, Path],
) -> Path | None:
    photo = thumbnails.get(str(asset.get("modelID", "")))
    if photo and photo.is_file():
        with Image.open(photo) as im:
            if cat == "carpet" or im.width <= im.height * 1.45:
                return photo
    style_val = asset.get("styleList")
    target_styles = set(style_val) if isinstance(style_val, list) else ({style_val} if style_val else set())
    target_hue = str(asset.get("Hue_category_dominant", ""))

    best_match: Path | None = None
    best_score = -1
    for item in by_path.values():
        if item.get("category") != cat:
            continue
        cand_path = thumbnails.get(str(item.get("modelID", "")))
        if not cand_path or not cand_path.is_file():
            continue
        with Image.open(cand_path) as cim:
            if cat != "carpet" and cim.width > cim.height * 1.45:
                continue
        item_styles = set(item["styleList"]) if isinstance(item.get("styleList"), list) else {str(item.get("styleList", ""))}
        score = 2 * len(target_styles & item_styles) + (2 if target_hue and item.get("Hue_category_dominant") == target_hue else 0)
        if score > best_score:
            best_score = score
            best_match = cand_path
    return best_match


def render_room(room: dict[str, Any], by_path: dict[str, dict[str, Any]], thumbnails: dict[str, Path]) -> Image.Image:
    """Render a photorealistic 1280×720 3D perspective room view; deterministic per room state."""
    kind = room.get("room_type") or room.get("_id", "livingroom").rsplit("_", 1)[0]
    if kind == "flex_room":
        kind = "other_room"

    items = [by_path[item["_id"]] for item in room.get("rule_furniture", ()) if item.get("_id") in by_path]
    by_category = {asset["category"]: asset for asset in items}
    theme = _infer_room_theme(items)
    aspect_bucket = round(float(room.get("aspect_ratio") or 1.0) * 10)

    scene = _render_3d_architecture(kind, theme, aspect_bucket).copy().convert("RGBA")

    # 1. Perspective wall architectural fixtures (TV console wall / bedroom window drapery)
    if kind == "livingroom" and "tv" in by_category:
        _composite_tv_wall_3d(scene, by_category["tv"])
    if kind == "bedroom" and "curtain" in by_category:
        _composite_curtain_3d(scene, kind, by_category["curtain"])

    # 2. Project floor carpet in 3D perspective BEFORE placing furniture on top
    carpet_asset = by_category.get("carpet")
    if carpet_asset:
        carpet_photo = _resolve_furniture_photo(carpet_asset, "carpet", by_path, thumbnails)
        _composite_carpet_3d(scene, kind, carpet_asset, carpet_photo)

    # 3. Place remaining furniture back-to-front with PBR shadows & reflections
    slots = dict(_SLOTS.get(kind, _SLOTS["livingroom"]))
    extra_cats = [c for c in by_category if c not in {"carpet", "tv", "curtain"} and c not in slots]
    for i, category in enumerate(extra_cats):
        slots[category] = (280 + (i % 4) * 240, 585 + (i // 4) * 70, 180, 160)

    for cat, (center_x, bottom_y, max_w, max_h) in slots.items():
        asset = by_category.get(cat)
        if not asset:
            continue
        photo = _resolve_furniture_photo(asset, cat, by_path, thumbnails)
        figure: Image.Image | None = None
        if photo:
            if cat == "sofas_backgroundwall":
                with Image.open(photo) as src:
                    figure = src.convert("RGBA")
                    cw, ch = figure.size
                    figure = figure.crop((round(cw * 0.06), round(ch * 0.06), round(cw * 0.94), round(ch * 0.94)))
            else:
                figure = _clean_product_cutout(photo, photo.stat().st_mtime_ns)

        if figure is None:
            figure = _shaded_3d_furniture_fallback(asset, max_w, max_h)
        else:
            scale = min(max_w / max(1, figure.width), max_h / max(1, figure.height))
            figure = figure.resize(
                (max(1, round(figure.width * scale)), max(1, round(figure.height * scale))),
                Image.Resampling.LANCZOS,
            )

        is_light = cat == "lighting" or cat.startswith("灯具")
        on_wall = cat in _ON_WALL
        _composite_furniture_with_pbr_shadow(scene, figure, center_x, bottom_y, on_wall, is_light)

        if kind == "bedroom" and cat == "nightstand":
            _composite_furniture_with_pbr_shadow(scene, figure, 886, bottom_y, False, False)
        if kind in {"livingroom", "diningroom"} and cat == "chair":
            mirrored = figure.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            offset_x = 374 if kind == "livingroom" else 795
            _composite_furniture_with_pbr_shadow(scene, mirrored, offset_x, bottom_y, False, False)

    return scene.convert("RGB")
