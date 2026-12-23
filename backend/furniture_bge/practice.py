"""Original metric OBJ practice meshes. No production SKU, image or supplier claims."""
from pathlib import Path
import math
import json
import zipfile

import numpy as np

from .catalog import save, describe, FIELDS
from .encoder import encode, unit, session, tokenizer
from .tasks import legacy

# Width, depth and height in mm. OBJ axes are X right, Y up and Z towards the viewer.
ITEMS = [
    ("sofa", "原木风", "栎木双人沙发", 1780, 810, 790),
    ("sofa", "北欧风", "雾灰三人沙发", 2140, 890, 830),
    ("sofa", "奶油风", "米白宽扶手沙发", 1980, 950, 755),
    ("carpet", "原木风", "麦色编织毯", 1800, 1200, 15),
    ("carpet", "北欧风", "灰蓝横纹毯", 2200, 1600, 18),
    ("carpet", "奶油风", "香草素面毯", 2000, 1400, 24),
    ("carpet", "现代简约风", "浅灰细边地毯", 2400, 1600, 12),
    ("bed", "原木风", "木格双人床", 1600, 2120, 920),
    ("bed", "北欧风", "雾色高脚床", 1830, 2160, 960),
    ("bed", "侘寂风", "砂褐低床", 1740, 2200, 740),
    ("desk", "原木风", "浅木写字台", 1320, 620, 745),
    ("desk", "侘寂风", "烟棕窄书桌", 1150, 530, 740),
    ("book_cabinet", "原木风", "橡木开放书架", 920, 345, 1790),
    ("book_cabinet", "侘寂风", "砂岩色矮书架", 1230, 340, 1100),
    ("dinning_table", "原木风", "六人长餐桌", 1720, 850, 750),
    ("chair", "原木风", "木背软垫餐椅", 460, 520, 815),
]
PALETTE = {"原木风": ("Beige_Taupe","d9c5a4","bc925d"), "奶油风": ("White_Cream","f6ebd4","d9bfa1"),
           "北欧风": ("Grey","a8b1b8","bba180"), "现代简约风": ("Grey","969a9c","454852"),
           "侘寂风": ("Brown","a48d78","785e47")}


def mesh(category, style, width, depth, height, stem):
    # Extruded rounded rectangles, with independent material groups for upholstery and frame.
    vertices, faces = [], []
    def block(w, d, y, h, x=0, z=0, material="frame", radius=5):
        r = min(w*.48, d*.48, radius)
        ring = []
        for j,(sx,sz) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
            for step in range(5):
                t = (j+step/4)*math.pi/2
                ring.append((x+sx*(w/2-r)+r*math.cos(t), z+sz*(d/2-r)+r*math.sin(t)))
        offset = 1+len(vertices)
        n = len(ring)
        for level in (y,y+h):
            vertices.extend((a,level,b) for a,b in ring)
        faces.append("usemtl "+material)
        for j in range(n):
            i,k = offset+j, offset+(j+1)%n
            faces.append(f"f {i} {i+n} {k+n} {k}")
        for j in range(1,n-1):
            faces.append(f"f {offset} {offset+j} {offset+j+1}")
            faces.append(f"f {offset+n} {offset+n+j+1} {offset+n+j}")

    w,d,h = width,depth,height
    def legs(top, side, inset):
        for x in (-1,1):
            for z in (-1,1):
                block(side,side,0,top,x*(w/2-inset),z*(d/2-inset),radius=side*.35)
    if category == "carpet":
        block(w,d,0,h-1,material="cloth",radius=50)
        if style == "北欧风":
            for z in range(-600,601,200):
                block(w-40,25,h-1,1,z=z)
        else:
            block(w-60,d-60,h-1,1,material="cloth" if style=="奶油风" else "trim",radius=40)
    elif category in ("desk","dinning_table"):
        legs(h-42,52,73)
        block(w,d,h-42,42,radius=34)
        for side in (-1,1):
            block(w-146,25,h-102,60,z=side*(d/2-73))
    elif category == "chair":
        legs(390,37,39)
        block(w,d,390,30,radius=38)
        block(w-20,d-70,420,45,z=28,material="cloth",radius=45)
        for side in (-1,1):
            block(37,37,420,h-420,x=side*(w/2-39),z=-d/2+39)
        block(w,41,h-156,156,z=-d/2+39,radius=19)
    elif category == "book_cabinet":
        legs(130,45,42)
        for side in (-1,1):
            block(28,d,130,h-130,x=side*(w/2-14))
        for y in np.linspace(130,h-32,6 if h>1500 else 4):
            block(w-56,d,y,32)
        block(w-56,12,130,h-130,z=-d/2+6,material="trim")
    elif category == "bed":
        low = 65 if style=="侘寂风" else 170
        legs(low,75,96)
        block(w,d,low,150,radius=42)
        block(w-50,d-120,low+150,175,z=40,material="cloth",radius=68)
        block(w,72,low+150,h-low-150,z=-d/2+36,radius=24)
        for side in (-1,1):
            block(w*.4,390,low+325,94,x=side*w*.222,z=-d/2+340,material="trim",radius=130)
    else:
        arm = 194 if style=="奶油风" else 120
        legs(155,65,100)
        block(w,d,155,108,radius=62)
        for side in (-1,1):
            block(arm,d,263,318,x=side*(w-arm)/2,material="cloth",radius=arm*.45)
        block(w-arm*2,180,263,h-263,z=-d/2+90,material="cloth",radius=55)
        n=3 if w>2000 else 2
        step=(w-arm*2)/n
        for j in range(n):
            block(step-8,d-188,263,170,x=(j-(n-1)/2)*step,z=90,material="cloth",radius=58)
    np.testing.assert_allclose(np.ptp(np.array(vertices),axis=0),[w,h,d],atol=.01)
    lines = [f"mtllib {stem}.mtl", f"o {stem}"] + ["v %.6f %.6f %.6f" % tuple(v/1000 for v in xyz) for xyz in vertices]
    return "\n".join(lines+faces)+"\n"


def generate(out):
    folder = out/"practice"
    folder.mkdir(exist_ok=True,parents=True)
    assets = []
    for i,(cat,style,name,w,d,h) in enumerate(ITEMS,1):
        key=f"practice_{i:02d}"
        hue,cloth,frame=PALETTE[style]
        mtl=""
        for material, color in (("frame",frame),("cloth",cloth),("trim","ded6c9")):
            mtl += "newmtl "+material+"\nKd "+" ".join(f"{x/255:.4f}" for x in bytes.fromhex(color))+"\n\n"
        (folder/(key+".mtl")).write_text(mtl,encoding="ascii")
        (folder/(key+".obj")).write_text(mesh(cat,style,w,d,h,key),encoding="ascii")
        fabric=cat in ("carpet","sofa")
        tags=[hue,"Fabric" if fabric else "Wood",
              "Airy_Slim" if cat in ("desk","chair","dinning_table") else "Standard",
              "Rectilinear","Rounded","Grounded" if cat=="carpet" else "Leggy",
              "Geometric" if cat=="carpet" and style=="北欧风" else "Solid",
              "Soft_Plush" if fabric else "Smooth_Sleek"]
        assets.append(dict(modelID=key, modelName=name, category=cat, styleList=[style],
                           source="synthetic_practice", file=key+".obj", size_mm=[w,d,h],
                           **dict(zip(FIELDS,tags))))
    save(folder/"assets.json",assets)
    with zipfile.ZipFile(out/"practice.zip","w",compression=zipfile.ZIP_DEFLATED) as pack:
        for f in sorted(folder.iterdir()):
            if f.name=="assets.json" or f.stem in {a["modelID"] for a in assets}:
                pack.write(f, f.name)
    return assets


def check(out):
    assets = generate(out)
    rows = legacy(assets,"styleList")
    engine, tok = session(out/"furniture.onnx"),tokenizer(out)
    vectors = unit(encode(engine,tok,[describe(a) for a in assets])[0])
    np.save(out/"practice-index.npy",vectors)
    original = json.loads((out/"catalog.json").read_text("utf-8"))
    verified = legacy(original,"verified_styles")
    gaps = [r["id"] for r, old in zip(rows,verified) if not old["positive"]]
    missing = [r["id"] for r in rows if r["id"] in gaps and not r["positive"]]
    save(out/"practice-coverage.json", dict(gaps=gaps, missing=missing,
         candidates={r["id"]:[assets[i]["modelID"] for i in r["positive"]] for r in rows}))
    print("Supplemental practice meshes", len(assets), "uncovered",missing)
    if missing:
        raise ValueError("Missing practice examples")

if __name__=="__main__":
    import sys
    target = Path(sys.argv[1])
    if (target/"furniture.onnx").exists():
        check(target)
    else:
        generate(target)
