"""Catalog entries for portfolio products and verified acceptance benchmark assets."""
from __future__ import annotations

from pathlib import Path
from PIL import Image

from app.config import PROJECT_ROOT

_ALBUM = {
    "living": [
        ("sofa", "云朵布艺沙发", "奶油风|法式风", "White_Cream", "Fabric", "rounded"),
        ("sofa", "灰褐低靠沙发", "侘寂风|宋式美学风", "Neutral", "Fabric", "low"),
        ("sofa", "现代细腿沙发", "现代简约风|意式轻奢风", "Grey", "Fabric", "airy"),
        ("sofa", "北欧浅灰沙发", "北欧风", "Grey", "Fabric", "airy"),
        ("sofa", "浅橡木布艺沙发", "原木风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("sofa", "蜂蜜橡木沙发", "原木风|新中式风", "Brown", "Wood", "rounded"),
        ("carpet", "奶油白绒地毯", "奶油风|法式风", "White_Cream", "Fabric", "rounded"),
        ("carpet", "灰褐素纹地毯", "侘寂风", "Neutral", "Fabric", "textured"),
        ("carpet", "浅米天然平织地毯", "原木风|宋式美学风", "White_Cream", "Fabric", "textured"),
        ("carpet", "北欧浅灰几何地毯", "北欧风|法式风", "Grey", "Fabric", "geometric"),
        ("carpet", "中灰素面地毯", "现代简约风", "Grey", "Fabric", "solid"),
        ("carpet", "暖棕黄麻地毯", "原木风|新中式风", "Brown", "Fabric", "textured"),
    ],
    "dining": [
        ("tea_table", "奶油椭圆茶几", "奶油风|法式风", "White_Cream", "Wood", "rounded"),
        ("tea_table", "北欧雾蓝木茶几", "北欧风", "Blue", "Wood", "rounded"),
        ("tea_table", "浅橡木茶几", "原木风|现代简约风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("dinning_table", "浅橡木长餐桌", "原木风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("dinning_table", "北欧细腿圆餐桌", "北欧风|原木风", "Beige_Taupe", "Wood", "rounded"),
        ("dinning_table", "现代灰木餐桌", "现代简约风|意式轻奢风", "Grey", "Wood", "airy"),
        ("chair", "浅橡木布面餐椅", "原木风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("chair", "北欧浅灰布面餐椅", "北欧风|原木风", "Grey", "Fabric", "airy"),
        ("chair", "现代灰褐餐椅", "现代简约风|意式轻奢风", "Neutral", "Fabric", "airy"),
        ("lighting", "现代象牙白陶瓷吊灯", "现代简约风|奶油风|宋式美学风", "White_Cream", "Ceramic", "rounded"),
        ("sofa", "橄榄绿布艺沙发", "北欧风|现代简约风|法式中古风", "Green", "Fabric", "airy"),
        ("separate_sofa", "奶油布艺单人沙发", "奶油风|法式风", "White_Cream", "Fabric", "rounded"),
    ],
    "bedroom": [
        ("bed", "现代浅灰细腿床", "现代简约风|意式轻奢风", "Grey", "Fabric", "airy"),
        ("bed", "北欧浅灰薄床架", "北欧风", "Grey", "Wood", "airy"),
        ("bed", "奶油米白软包床", "奶油风|法式风", "White_Cream", "Fabric", "rounded"),
        ("bed", "浅木低床架", "原木风", "Beige_Taupe", "Wood", "low"),
        ("bed", "侘寂灰褐木床", "侘寂风|新中式风", "Beige_Taupe", "Wood", "textured"),
        ("bed", "轻盈浅木儿童床", "原木风", "Beige_Taupe", "Wood", "airy"),
        ("wardrobe", "现代浅灰平板衣柜", "现代简约风|意式轻奢风", "Grey", "Wood", "solid"),
        ("wardrobe", "北欧浅木衣柜", "北欧风|奶油风", "White_Cream", "Wood", "solid"),
        ("wardrobe", "浅橡木衣柜", "原木风|宋式美学风", "Beige_Taupe", "Wood", "textured"),
        ("nightstand", "浅木床头柜", "原木风|北欧风|侘寂风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("nightstand", "奶油白床头柜", "现代简约风|奶油风|法式风", "White_Cream", "Wood", "rounded"),
        ("lighting", "暖白布罩落地灯", "侘寂风|奶油风|宋式美学风", "White_Cream", "Fabric", "airy"),
    ],
    "study": [
        ("desk", "浅橡木书桌", "原木风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("desk", "侘寂灰褐书桌", "侘寂风", "Brown", "Wood", "textured"),
        ("desk", "侘寂浅木细腿书桌", "侘寂风", "Beige_Taupe", "Wood", "airy"),
        ("desk", "现代哑光灰书桌", "现代简约风|意式轻奢风", "Grey", "Wood", "solid"),
        ("book_cabinet", "浅橡木书柜", "原木风|宋式美学风", "Beige_Taupe", "Wood", "airy"),
        ("book_cabinet", "侘寂灰褐木纹书柜", "侘寂风", "Brown", "Wood", "textured"),
        ("book_cabinet", "侘寂浅米木纹书柜", "侘寂风", "Beige_Taupe", "Wood", "textured"),
        ("book_cabinet", "现代白色书柜", "现代简约风", "White_Cream", "Wood", "solid"),
        ("separate_sofa", "北欧奶白木腿休闲椅", "北欧风|奶油风|原木风", "White_Cream", "Fabric", "airy"),
        ("sofas_backgroundwall", "奶油弧面沙发背景墙", "奶油风|现代简约风", "White_Cream", "Coating_Base", "rounded"),
        ("local_side_table", "浅橡木细腿边几", "原木风|现代简约风", "Beige_Taupe", "Wood", "airy"),
        ("entrance_cabinet", "橡木玄关柜", "原木风|现代简约风", "Beige_Taupe", "Wood", "solid"),
    ],
    "extras": [
        ("tv", "暖白现代电视墙", "现代简约风|奶油风", "White_Cream", "Coating_Base", "solid"),
        ("local_side_table", "浅木细腿方边几", "现代简约风|原木风", "Beige_Taupe", "Wood", "airy"),
        ("dinning_board", "奶油白平板餐边柜", "奶油风|现代简约风", "White_Cream", "Wood", "solid"),
        ("curtain", "奶油白落地亚麻窗帘", "奶油风|现代简约风|宋式美学风", "White_Cream", "Fabric", "textured"),
    ],
}

# Verified platform modelIDs from the A2 acceptance test suite & demo screenshots:
# (modelID, category, modelName, styles, hue, material, clone_thumbnail_id, demo_color)
_ACCEPTANCE_BENCHMARK_ASSETS = (
    ("37288046748370092", "carpet", "现代简约深灰布艺地毯 (Carpet_000001)", "现代简约风", "Grey", "Fabric", "910000000010", "#686a6c"),
    ("37288046748370108", "carpet", "轻奢浅灰混纺地毯 (Carpet_000018)", "意式轻奢风|现代简约风|法式风", "Grey", "Fabric", "910000000009", "#9e9d99"),
    ("37297754036503724", "bed", "宋式美学米白布艺床 (bed_tuoyuan_000118)", "宋式美学风|奶油风", "White_Cream", "Fabric", "910000000202", "#ded5c8"),
    ("37297754034013356", "bed", "新中式胡桃实木双人床 (bed_tuoyuan_000096)", "新中式风|原木风|现代简约风", "Brown", "Wood", "910000000203", "#8b6343"),
    ("37303981987202220", "separate_sofa", "现代简约米白布艺单椅 (Sofa_000018)", "现代简约风|奶油风", "White_Cream", "Fabric", "910000000111", "#e5ddd0"),
    ("37303981987464364", "separate_sofa", "意式现代深灰休闲单椅 (Sofa_000024)", "现代简约风|意式轻奢风", "Grey", "Fabric", "910000000308", "#7e7e80"),
    ("37303982018266284", "separate_sofa", "法式奶油弧形单人沙发 (Sofa_000031)", "法式风|奶油风", "White_Cream", "Fabric", "910000000111", "#ebe3d5"),
    ("37303982018266901", "separate_sofa", "现代胡桃木框休闲单椅 (Sofa_000045)", "现代简约风|原木风|宋式美学风", "Brown", "Wood", "910000000308", "#9c7248"),
)


def portfolio_products() -> tuple[dict, dict]:
    """Extract fixed atlas cells as independent files and register acceptance benchmark assets."""
    directory = PROJECT_ROOT / "app/demo_assets"
    output = PROJECT_ROOT / "data/local-demo/portfolio-images"
    assets, images = {}, {}
    for group, (atlas, rows) in enumerate(_ALBUM.items()):
        path = directory / f"{atlas}.png"
        if not path.is_file():
            continue
        output.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as sheet:
            w, h = sheet.size
            columns = 2 if atlas == "extras" else 3
            row_count = len(rows) // columns
            for index, (category, name, styles, hue, material, form) in enumerate(rows):
                col, row = index % columns, index // columns
                model_id = str(910000000000 + group * 100 + index)
                image = output / f"{model_id}.jpg"
                if not image.exists() or image.stat().st_mtime < path.stat().st_mtime:
                    x, y = w * col / columns, h * row / row_count
                    tile = sheet.crop((round(x + w * .009), round(y + h * .007),
                                       round(x + w / columns - w * .009), round(y + h / row_count - h * .007)))
                    tile.convert("RGB").save(image, quality=92)
                assets[model_id] = {
                    "modelID": model_id, "modelName": name, "category": category,
                    "filePath": f"/Z/003Prod_Model_test_vrscene/LOCAL_PORTFOLIO/product_{model_id}/product_{model_id}.vrscene",
                    "styleList": styles.split("|"), "Hue_category_dominant": hue, "Mat_category_dominant": material,
                    "Mat_Tactility": "Soft_Plush" if material == "Fabric" else "Rough_Raw" if form == "textured" else "Smooth_Sleek",
                    "Surface_Pattern": "Geometric" if form == "geometric" else "Texture_Only" if form == "textured" else "Solid",
                    "Corner_Type": "Rounded" if form in {"rounded", "airy"} else "Sharp",
                    "Line_Style": "Curvilinear" if form == "rounded" else "Rectilinear",
                    "Visual_Mass": "Airy_Slim" if form == "airy" else "Standard",
                    "Form_Support": "Leggy" if form == "airy" and category not in {"carpet", "lighting"} else "Grounded",
                    "Spatial_Effect": "Expanding" if form == "airy" or hue in {"White_Cream", "Beige_Taupe"} else "Neutral",
                    "Mat_Sheen": "Matte", "Surface_Gloss": "Matte",
                    "Dense_Caption": f"{name} {styles.replace('|', ' ')} {hue} {material} {form}",
                    "has_product_image": True, "image_source": "generated_portfolio",
                    "demo_label": f"{category} / #{model_id}", "demo_color": "#ccc0b0",
                }
                images[model_id] = image

    for model_id, category, name, styles, hue, material, clone_id, demo_color in _ACCEPTANCE_BENCHMARK_ASSETS:
        thumb = images.get(clone_id)
        if not thumb:
            continue
        assets[model_id] = {
            "modelID": model_id,
            "modelName": name,
            "category": category,
            "filePath": f"/Z/003Prod_Model_test_vrscene/PLATFORM_VERIFIED/asset_{model_id}/asset_{model_id}.vrscene",
            "styleList": styles.split("|"),
            "Hue_category_dominant": hue,
            "Mat_category_dominant": material,
            "Mat_Tactility": "Soft_Plush" if material == "Fabric" else "Smooth_Sleek",
            "Surface_Pattern": "Solid",
            "Corner_Type": "Rounded",
            "Line_Style": "Rectilinear",
            "Visual_Mass": "Standard",
            "Form_Support": "Grounded",
            "Spatial_Effect": "Expanding" if hue in {"White_Cream", "Beige_Taupe"} else "Neutral",
            "Mat_Sheen": "Matte",
            "Surface_Gloss": "Matte",
            "Dense_Caption": f"{name} {styles.replace('|', ' ')} {hue} {material}",
            "has_product_image": True,
            "image_source": "platform_verified",
            "demo_label": f"{category} / #{model_id}",
            "demo_color": demo_color,
        }
        images[model_id] = thumb

    return assets, images
