"""Small offline perspective renderer for traced floor plans and proxy furniture."""
from itertools import combinations

import numpy as np
from PIL import Image, ImageColor

_COLORS = {
    "White_Cream": "#e6d9c8", "Beige_Taupe": "#baa38c", "Grey": "#81848b",
    "Neutral": "#94887c", "Brown": "#9e7957", "Black": "#353539",
    "Blue": "#5f7d94", "Green": "#76816c", "White": "#e5e2da",
}


def _rgb(color):
    value = ImageColor.getrgb(color) if isinstance(color, str) else color
    return np.asarray(value[:3], dtype=np.float32)


def _inside(x, z, outline):
    inside = np.zeros_like(x, dtype=bool)
    for (ax, az), (bx, bz) in zip(outline, np.roll(outline, -1, axis=0)):
        if abs(bz - az) > 1e-6:
            inside ^= ((az > z) != (bz > z)) & (x < ax + (z - az) * (bx - ax) / (bz - az))
    return inside


def _main_bay(outline):
    xs, zs = [np.unique(outline[:, axis]) for axis in (0, 1)]
    xm, zm = np.meshgrid((xs[1:] + xs[:-1]) / 2, (zs[1:] + zs[:-1]) / 2)
    contained = _inside(xm, zm, outline)
    best = (0, 0, 1, 1)
    area = 0
    for i, j in combinations(range(len(xs)), 2):
        for a, b in combinations(range(len(zs)), 2):
            current = (xs[j] - xs[i]) * (zs[b] - zs[a])
            if current > area and contained[a:b, i:j].all():
                area, best = current, (xs[i], zs[a], xs[j], zs[b])
    if not area:
        raise ValueError("房间轮廓过小，无法生成三维预览")
    return best


def _orient(room):
    contour = np.asarray(room["floor_plan"], dtype=np.float32)
    edge = room.get("window_edge")
    if edge is not None:
        a, b = contour[edge], contour[(edge + 1) % len(contour)]
        if abs(a[1] - b[1]) > abs(a[0] - b[0]):
            contour = contour[:, ::-1].copy()
        if contour[edge, 1] < np.median(contour[:, 1]):
            contour[:, 1] *= -1
    elif np.ptp(contour[:, 1]) < np.ptp(contour[:, 0]):
        contour = contour[:, ::-1].copy()
    contour -= contour.min(axis=0)
    return contour, edge


def _furniture(room, assets, bay):
    # shortcut: fixed procedural families, not manufacturer meshes or a placement optimizer.
    x0, z0, x1, z1 = bay
    w, d = x1 - x0, z1 - z0
    by_cat = {assets[item["_id"]]["category"]: assets[item["_id"]]
              for item in room.get("rule_furniture", []) if item["_id"] in assets}
    boxes = []

    def box(u, v, width, depth, bottom, height, color, bevel=.012, fabric=False):
        if width > 0 and depth > 0 and height > 0:
            x, z = x0 + u * w, z0 + v * d
            boxes.append(((x - width/2, bottom, z - depth/2),
                          (x + width/2, bottom + height, z + depth/2), _rgb(color),
                          min(bevel,width*.48,depth*.48,height*.48), fabric))

    def color(cat, default):
        asset = by_cat.get(cat, {})
        hue = asset.get("Hue_category_dominant")
        if cat in {"tea_table","dinning_table","dinning_board","local_side_table","entrance_cabinet","nightstand"}:
            if hue in {"White_Cream","Grey","Neutral"} and not asset.get("has_product_image"):
                return "#a0836c"
        return _COLORS.get(hue, default)

    def table(cat, u, v, width, depth, height):
        tone = color(cat, "#ab8564")
        box(u, v, width, depth, height - .075, .075, tone, .03)
        leg = min(.10, width / 5)
        for du in (-.36, .36):
            for dv in (-.34, .34):
                box(u + du*width/w, v + dv*depth/d, leg, leg, .005, height-.075, tone)

    if "carpet" in by_cat:
        rug = by_cat["carpet"]
        rounded = rug.get("Corner_Type") == "Rounded" or "圆" in rug.get("modelName","")
        box(.49, .58, w*(.68 if rounded else .72), d*.46, .002, .024,
            color("carpet", "#aaa094"), .009, True)
    if "sofa" in by_cat:
        tone = color("sofa", "#c4b09a")
        slim = by_cat["sofa"].get("Visual_Mass") == "Airy_Slim"
        breadth, length = min(.76 if slim else .90, w*.26), min(2.35, d*.51)
        xx, zz = .81, .63
        box(xx, zz, breadth, length, .12, .25, tone, .07, True)
        box(xx + breadth*.36/w, zz, breadth*.28, length, .32, .54, tone, .08, True)
        for p in (-.39, .39):
            box(xx, zz + length*p/d, breadth, .14, .32, .29, tone, .058, True)
        for p in (-.27, 0, .27):
            box(xx - breadth*.09/w, zz + length*p/d, breadth*.70, length*.25, .35, .105, tone, .046, True)
    if "tea_table" in by_cat:
        table("tea_table", .47, .57, min(.83,w*.29), min(1.06,d*.28), .38)
    if "separate_sofa" in by_cat:
        tone = color("separate_sofa", "#b29c87")
        size = min(.62, w*.23, d*.21)
        box(.22,.80,size,size,.15,.28,tone,.07,True)
        box(.22,.80+size*.40/d,size,.13,.38,.49,tone,.055,True)
    if "tv" in by_cat:
        box(.105,.61,min(.32,w*.12),min(2.20,d*.62),.05,.31,color("tv","#997653"))
        box(.06,.61,.08,min(1.75,d*.48),.78,.92,"#292b2d")
    if "sofas_backgroundwall" in by_cat:
        tone = _rgb(color("sofas_backgroundwall","#beb2a2"))
        tone = tone*.60+_rgb("#d8cbb8")*.40
        box(.976,.63,.045,d*.46,.72,1.45,tone)
    if "local_side_table" in by_cat:
        table("local_side_table",.82,.34,min(.42,w*.15),min(.42,d*.14),.48)
    if "dinning_table" in by_cat:
        if room["room_type"] == "livingroom":
            table("dinning_table",.21,.31,min(.78,w*.24),min(.62,d*.18),.72)
        else:
            table("dinning_table",.52,.62,min(1.42,w*.52),min(.88,d*.29),.76)
    if "desk" in by_cat:
        table("desk",.58,.73,min(1.42,w*.51),min(.62,d*.25),.76)
    if "chair" in by_cat:
        tone = color("chair","#a18668")
        size = min(.48,w*.23,d*.18)
        u,v = (.20,.20) if room["room_type"] == "livingroom" else (.50,.48)
        box(u,v,size,size,.10,.35,tone,.04)
        box(u,v-size*.36/d,size,.08,.43,.43,tone,.03)
    if "bed" in by_cat:
        tone = color("bed","#bfa990")
        ww, dd = min(1.72,w*.68), min(2.02,d*.58)
        box(.50,.65,ww,dd,.11,.26,tone,.07,True)
        box(.50,.65,ww*.97,dd*.94,.36,.20,"#dbd1c0",.08,True)
        box(.50,.65+dd*.46/d,ww,.14,.27,.89,tone,.06,True)
        for p in (-.24,.24):
            box(.50+ww*p/w,.65+dd*.33/d,ww*.43,dd*.19,.55,.095,"#f0e7d9",.042,True)
    for cat, u, v, width, depth, height in (
        ("nightstand",.18,.78,.43,.43,.54), ("wardrobe",.85,.48,.58,.96,2.10),
        ("book_cabinet",.20,.76,.66,.34,1.86), ("dinning_board",.20,.88,.92,.37,.92),
        ("entrance_cabinet",.13,.28,.28,.65,1.30), ("卫浴/浴室柜",.29,.77,.70,.42,.81),
        ("卫浴/马桶",.72,.63,.45,.53,.49), ("卫浴/淋浴房",.80,.88,.33,.38,1.95),
        ("curtain",.83,.96,.42,.08,2.42),
    ):
        if cat in by_cat:
            box(u,v,min(width,w*.22),min(depth,d*.26),.05,height,color(cat,"#bba48e"))
    if room["room_type"] == "kitchen":
        box(.78,.71,w*.34,d*.42,.02,.82,"#b9ad9c")
        box(.78,.71,w*.35,d*.44,.84,.062,"#e3ddd2")
    if "lighting" in by_cat:
        box(.54,.57,min(.025,w*.03),.025,2.41,.27,"#6c6052")
        tone = _rgb(color("lighting","#d3bd9e"))*.40+_rgb("#f7dfba")*.60
        box(.54,.57,min(.32,w*.24),min(.32,d*.22),2.30,.13,tone)
    return boxes


def render_geometry(room, assets):
    outline, window = _orient(room)
    bay = _main_bay(outline)
    x0,z0,x1,z1 = bay
    w,d = x1-x0,z1-z0
    height = 2.70  # assumed ceiling; drawings do not provide elevations
    camera = np.array((x0+w*.46, 1.46, z0+min(.32,d*.12)), dtype=np.float32)
    widths = np.linspace(-1,1,960,dtype=np.float32)
    heights = np.linspace(1,-1,552,dtype=np.float32)
    xx, yy = np.meshgrid(widths,heights)
    rays = (xx*.77, yy*.44-.075, np.ones_like(xx))
    depth = np.full(xx.shape,np.inf,dtype=np.float32)
    frame = np.full((*xx.shape,3),246,dtype=np.float32)
    boxes = _furniture(room, assets, bay)

    def paint(t, visible, color, shade):
        take = visible & (t > .025) & (t < depth)
        depth[take] = t[take]
        if isinstance(color, np.ndarray) and color.ndim == 3:
            frame[take] = color[take] * shade[take, None]
        else:
            frame[take] = _rgb(color) * (shade[take, None] if isinstance(shade,np.ndarray) else shade)

    with np.errstate(divide="ignore",invalid="ignore"):
        for level in (0, height):
            t = (level-camera[1]) / np.where(abs(rays[1]) > 1e-6, rays[1], np.nan)
            px,pz = camera[0]+rays[0]*t,camera[2]+t
            inside = _inside(px,pz,outline)
            if level:
                paint(t,inside,"#faf6ee",.97)
                continue
            tile = .25 if room["room_type"] in {"bedroom","other_room"} else .62
            grout = ((px % tile < .009) | (pz % (1.06 if tile==.25 else tile) < .009))
            shade = .86 + .16*np.clip((pz-z0)/max(d,.1),0,1) - .11*grout
            if window is not None:
                sunbeam = np.clip(1-abs((px-x0)/w-.54-.26*(z1-pz)/d)*3.2,0,1)
                shade += .10*sunbeam*np.clip((pz-z0)/d,0,1)
            for low,high,_,_,_ in boxes:
                if low[1] > .24:
                    continue
                ddx=np.maximum(np.maximum(low[0]-px,px-high[0]),0)
                ddz=np.maximum(np.maximum(low[2]-pz,pz-high[2]),0)
                shade -= .12*np.exp(-11*(ddx+ddz))
            paint(t,inside,"#c6ad91" if tile==.25 else "#ded7ce",np.maximum(shade,.48))

        for i, ((ax,az),(bx,bz)) in enumerate(zip(outline,np.roll(outline,-1,axis=0))):
            ex,ez = bx-ax,bz-az
            den = rays[0]*ez-ex
            den = np.where(abs(den)>1e-6,den,np.nan)
            t = ((ax-camera[0])*ez-(az-camera[2])*ex)/den
            u = ((ax-camera[0])-(az-camera[2])*rays[0])/den
            hy = camera[1]+t*rays[1]
            length = np.hypot(ex,ez)
            visible = (u>=0)&(u<=1)&(hy>=0)&(hy<=height)
            light = .91 + .07*np.clip(hy,0,height)/height
            light *= (.90 if abs(ez) > abs(ex) else 1)
            light -= .13*(hy<.08)
            light -= .06*np.exp(-np.abs(t)*.44)
            if i == window and length > .75:
                opening = (u>.09)&(u<.91)&(hy>.30)&(hy<2.38)
                bars = ((u-.09) % .205 < min(.052/length,.05)) | (abs(hy-1.34)<.025) | (hy<.35) | (hy>2.33)
                sky_level = np.clip((hy-1.02)/1.36,0,1)
                sky = _rgb("#ebeeea") + sky_level[...,None]*(_rgb("#b8ced9")-_rgb("#ebeeea"))
                hill = hy < .87 + .11*np.sin(u*12) + .14*np.cos(u*4)
                sky = np.where(hill[...,None],_rgb("#adb9a5"),sky)
                sky = np.where(bars[...,None],_rgb("#343734"),sky)
                paint(t,visible & opening,sky,np.ones_like(t))
            paint(t,visible,"#e8dfd1",light)

        safe = [np.where(abs(a)>1e-6,a,1e-6) for a in rays]
        for low,high,tone,radius,fabric in boxes:
            planes = [((lo-c)/ray,(hi-c)/ray) for lo,hi,c,ray in zip(low,high,camera,safe)]
            near = [np.minimum(a,b) for a,b in planes]
            far = [np.maximum(a,b) for a,b in planes]
            entry = np.maximum(np.maximum(near[0],near[1]),near[2])
            leave = np.minimum(np.minimum(far[0],far[1]),far[2])
            iy,ix = np.nonzero((entry<leave)&(entry<depth)&(entry>.025))
            if not len(iy):
                continue
            ray = np.stack([a[iy,ix] for a in rays],axis=1)
            speed = np.linalg.norm(ray,axis=1)
            t = entry[iy,ix]
            center = (np.asarray(high)+low)*.5
            inner = (np.asarray(high)-low)*.5-radius
            for _ in range(10):
                point = camera+ray*t[:,None]
                rel = point-center
                distance = abs(rel)-inner
                radial = np.linalg.norm(np.maximum(distance,0),axis=1)
                sdf = radial+np.minimum(np.max(distance,axis=1),0)-radius
                t += np.maximum(sdf,0)/speed
            keep = (abs(sdf)<.004)&(t<leave[iy,ix])&(t<depth[iy,ix])
            iy,ix = iy[keep],ix[keep]
            normals = np.sign(rel[keep])*np.maximum(distance[keep],0)/np.maximum(radial[keep,None],1e-5)
            light = np.clip(.76 + normals @ np.array((-.11,.24,.055)),.62,1.10)
            if fabric:
                grain = np.sin(point[keep,0]*177)*np.sin(point[keep,2]*161+point[keep,1]*195)
                light += .012*grain
            depth[iy,ix] = t[keep]
            frame[iy,ix] = tone*light[:,None]
    return Image.fromarray(np.uint8(np.clip(frame,0,255)))
