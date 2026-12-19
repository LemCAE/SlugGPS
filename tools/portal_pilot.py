"""Prepare a fixed, independent white-cat map reading trial. No live routing."""
import itertools
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from navigation_builder.dataset import Dataset, tiles
from navigation_builder.geometry import extract
from navigation_builder.portals import classify_portals

ROOT = Path("runtime/navigation-builder/portal-pilot")
REPEAT = "35 01 59 16 33 19 49".split()
GROUPS = {
    "双口小房": "CC_A12 DS_A23 GW_A12 GW_A22 HI_A11 HI_A25 LF_A03 LF_A04 SB_A05 SB_A08 SH_A06 SI_A20",
    "多口小房": "CC_A15 DS_A06 DS_A22 GW_A11 HI_A24 LF_A14 SH_A14 SI_A18 SU_A22 SU_A33 UW_A09 VS_A01",
    "分隔候选": "LF_A11 SS_E01 SS_E06 DM_CROSSOVER01 DM_I06 DM_LAB5 MS_CROSSOVER01 VS_B08",
    "大高差": "CC_A16 CC_B06 CC_B10 DS_C04 GW_C07 HI_B12 HI_B05 LF_B05",
    "攀爬与内管": "CC_B04 CC_B08 CC_C08 DS_A02 GW_B02 HI_A17 HI_B06 SU_A20",
    "水域与舌草": "DS_A08 DS_A17 DS_B01 LF_H01 LF_D04 SB_A03",
    "导航回归": "SB_H02 SU_A39 SU_A06 SU_A53 HI_C04 RM_LCUPSIDE",
}


def draw(room, geometry, ports, pipes, path):
    w, h = geometry.width, geometry.height
    s = min(12, max(6, 1480 // max(w, h)))
    b = 26
    image = Image.new("RGB", (w*s+2*b, h*s+2*b), "#edf3f6")
    d = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=16)
    small = ImageFont.load_default(size=11)
    water = room.room_asset["water_level_tile"]
    grid = tiles(room.terrain)

    def center(p):
        return b + p[0]*s + s//2, b + (h-1-p[1])*s + s//2

    for (x, y), tile in grid.items():
        u, v = b+x*s, b+(h-1-y)*s
        a, c = center((x, y))
        if y <= water or tile.terrain == 1:
            d.rectangle((u, v, u+s-1, v+s-1), "#2c404d" if tile.terrain == 1 else "#85cfef")
        if tile.terrain == 2:
            slope = geometry.slopes[geometry.index(x, y)]
            if slope:
                ix, iy = int("right" in slope), int("lower" in slope)
                d.polygon([(u+i*s, v+j*s) for i,j in [(ix,iy),(ix,1-iy),(1-ix,iy)]], "#2c404d")
            else:
                d.rectangle((u,v,u+s-1,v+s-1), "#87979f")
        if tile.terrain == 3:
            d.line((u,v,u+s-1,v), "#7247b8", 3)
        if 1 in tile.flags:
            d.line((a,v,a,v+s), "#c46100", 3)
        if 2 in tile.flags:
            d.line((u,c,u+s,c), "#c46100", 3)
        if 11 in tile.flags:
            d.polygon([(u,v+s),(a,v-1),(u+s,v+s)], "#f33859")
        if 8 in tile.flags:
            d.line((u,c,u+s,c), "#178ade", 2)
    lines = ImageDraw.Draw(image, "RGBA")
    for x in range(0,w,5):
        u = b+x*s
        lines.line((u,b,u,b+h*s), (67,118,143,60))
        if x%10 == 0:
            d.text((u,b/2),str(x),font=small,fill="#38586a",anchor="mm")
    for y in range(0,h,5):
        v = b+(h-y)*s
        lines.line((b,v,b+w*s,v), (67,118,143,60))
        if y%10 == 0:
            d.text((b/2,v),str(y),font=small,fill="#38586a",anchor="mm")
    for pipe in pipes:
        d.line([center(cell) for cell in pipe], "#13bdda", 2)
        for a,c in (center(pipe[0]),center(pipe[-1])):
            d.ellipse((a-4,c-4,a+4,c+4), "#00dbed", "#004876")
    anchors = [center(p["tile"]) for p in ports]
    occupied = []
    for p,(x,y) in zip(ports,anchors):
        def penalty(pt):
            a,c = pt
            cost = sum(100 for u,v in anchors+occupied if (a-u)**2+(c-v)**2 < 21**2)
            for dx,dy in itertools.product((-8,0,8), repeat=2):
                t = grid.get(((a+dx-b)//s,h-1-(c+dy-b)//s))
                if t and t.terrain != 1:
                    cost += 4 if t.flags else 1
            return cost
        options = [(x+dx,y+dy) for dx,dy in [(0,-21),(0,21),(21,0),(-21,0),
                   (17,17),(-17,17),(-17,-17),(17,-17)]]
        a,c = min((q for q in options if 11<=q[0]<image.width-11 and 11<=q[1]<image.height-11),key=penalty)
        occupied.append((a,c))
        p["label"] = [a,c]
        d.line((a,c,x,y),"#c70060",2)
        d.ellipse((x-4,y-4,x+4,y+4),"#ff0076","white")
        d.ellipse((a-10,c-10,a+10,c+10),"#aa0054","white")
        d.text((a,c),p["id"],font=font,anchor="mm",fill="white")
    image.save(path)
    return dict(scale=s, border=b, size=image.size)


def main():
    ds = Dataset("runtime/navigation-builder/phase0")
    tasks = [(group,n) for group,names in GROUPS.items() for n in names.split()]
    random.Random(312520).shuffle(tasks)
    if ROOT.exists() and any(ROOT.iterdir()):
        raise FileExistsError(f"Keep previous inputs and judgments in {ROOT}. Choose a fresh ROOT.")
    (ROOT/"maps").mkdir(parents=True, exist_ok=True)
    (ROOT/"prompt.txt").write_bytes(Path(__file__).with_name("portal_prompt.txt").read_bytes())
    cases = []
    for idx,(group,name) in enumerate(tasks,1):
        key = next(f"{prefix}/{name.split('_')[0]}/{name}" for prefix in ("white","downpour-white")
                   if f"{prefix}/{name.split('_')[0]}/{name}" in ds.rooms)
        room = ds.room(key)
        g = extract(room.terrain)
        audit = classify_portals(room,g,ds.rooms)
        assert not audit["unconfirmed_exported_slots"]
        ends = sorted((e for e in audit["shortcuts"] if e["role"]=="player_endpoint"), key=lambda e:e["slot"])
        ports = [dict(id=chr(65+i),slot=e["slot"],tile=e["start"],target=e["target"]) for i,e in enumerate(ends)]
        pipes = [e["path"] for e in audit["shortcuts"] if e["role"]=="player_internal" and e["start"]<e["end"]]
        assert len(ports)>=2 and len(pipes)==audit["player_internal_passages"]
        code = f"{idx:02d}"
        image = draw(room,g,ports,pipes,ROOT/"maps"/f"{code}.png")
        cases.append(dict(id=code, key=key, group=group, terrain=room.instance["terrain"],
                          width=g.width,height=g.height,water=room.room_asset["water_level_tile"],
                          ports=ports, pipes=[[p[0],p[-1]] for p in pipes], image=image))
    assert len({c["terrain"] for c in cases})==len(cases)==60
    data = dict(snapshot=ds.manifest["content_sha256"],cases=cases)
    (ROOT/"cases.json").write_text(json.dumps(data,ensure_ascii=False,indent=1), encoding="utf8")
    with (ROOT/"inputs.txt").open("w",encoding="utf8") as f:
        for c in cases:
            desc = " ".join(p["id"]+str(tuple(p["tile"])) for p in c["ports"])
            print(c["id"],f"{c['width']}x{c['height']}",desc,"water",c["water"],"pipes",c["pipes"],file=f)
    repeat = ROOT/"repeat"
    (repeat/"maps").mkdir(parents=True, exist_ok=True)
    (repeat/"prompt.txt").write_bytes((ROOT/"prompt.txt").read_bytes())
    inputs = (ROOT/"inputs.txt").read_text(encoding="utf8").splitlines()
    (repeat/"inputs.txt").write_text("\n".join(inputs[int(i)-1] for i in REPEAT),encoding="utf8")
    for i in REPEAT:
        (repeat/"maps"/f"{i}.png").write_bytes((ROOT/"maps"/f"{i}.png").read_bytes())


if __name__ == "__main__":
    main()
