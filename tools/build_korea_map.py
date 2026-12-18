"""지역 선택 지도 데이터(src/qtui/korea_map.json) 만들기.
통계청 SGIS 2018 경계(southkorea-maps)를 받아 단순화하고, 현재 행정구역(인천 미추홀구, 대구 군위군)에 맞춘다.
"""
import re
import json
import math
import sys

SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
         "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
         "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
         "경상남도": "경남", "제주특별자치도": "제주"}
W = 1000
LABEL_FIX = {"경기": (372, 128)}
TOL = 1.1
MIN_AREA = 40.0


def project(lon, lat, lat0=36.0):
    return lon * math.cos(math.radians(lat0)), -lat


def dp(points, tol):
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1e-12
        best, idx = 0.0, None
        for i in range(a + 1, b):
            x, y = points[i]
            d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def simplify_ring(ring, tol):
    if ring[0] == ring[-1]:
        ring = ring[:-1]
    far = max(range(len(ring)), key=lambda i: math.dist(ring[0], ring[i]))
    a = dp(ring[:far + 1], tol)
    b = dp(ring[far:] + [ring[0]], tol)
    return a[:-1] + b[:-1]


def area(ring):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def centroid(ring):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        c = x1 * y2 - x2 * y1
        a += c
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    a /= 2
    return (cx / (6 * a), cy / (6 * a)) if a else ring[0]


def inner_point(rings):
    outer = [r[0] for r in rings]
    ys = [y for r in outer for _, y in r]
    cy = sum(centroid(r)[1] * area(r) for r in outer) / sum(area(r) for r in outer)
    span = max(ys) - min(ys)
    best = None
    for k in range(-6, 7):
        y = cy + span * k / 30
        xs = []
        for poly in rings:
            for ring in poly:
                for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                    if (y1 > y) != (y2 > y):
                        xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for a, b in zip(xs[::2], xs[1::2]):
            score = (b - a) - abs(k) * span / 60
            if best is None or score > best[0]:
                best = (score, ((a + b) / 2, y))
    return best[1]


PREFIX = {"서울": "11", "부산": "21", "대구": "22", "인천": "23", "광주": "24", "대전": "25", "울산": "26", "세종": "29",
          "경기": "31", "강원": "32", "충북": "33", "충남": "34", "전북": "35", "전남": "36", "경북": "37", "경남": "38",
          "제주": "39"}
METROS = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종"]
RENAME = {"23": {"남구": "미추홀구"}}
MOVE = {"군위군": ("37", "22")}
DROP_WEST = {"옹진군": 126.35}
INSET = {"울릉군"}


def province_of(f) -> str:
    code, name = f["properties"]["code"][:2], f["properties"]["name"]
    if name in MOVE and code == MOVE[name][0]:
        code = MOVE[name][1]
    return next(p for p, c in PREFIX.items() if c == code)


def unit_name(f, prov: str) -> str:
    name = f["properties"]["name"]
    name = RENAME.get(PREFIX[prov], {}).get(name, name)
    if prov not in METROS:
        m = re.match(r"^(.+?시)(.+구)$", name)
        name = m.group(1) if m else name
    return name


def shape(polys_ll, tf, tol, min_area):
    out = []
    for poly in polys_ll:
        rings = []
        for i, ring in enumerate(poly):
            pts = [tf(*project(*pt)) for pt in ring]
            if area(pts) < min_area:
                if i == 0:
                    break
                continue
            simp = simplify_ring(pts, tol)
            if len(simp) >= 4:
                rings.append([[round(x, 1), round(y, 1)] for x, y in simp])
        if rings:
            out.append(rings)
    return out


def geo_polys(f):
    g = f["geometry"]
    return g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]


def build_detail(muni, provinces, prov):
    groups = {}
    for f in muni:
        if province_of(f) == prov:
            name = unit_name(f, prov)
            polys = geo_polys(f)
            if name in DROP_WEST:
                polys = [p for p in polys if min(x for x, _ in p[0]) >= DROP_WEST[name]]
            groups.setdefault(name, []).extend(polys)
    pts = [project(*pt) for n, ps in groups.items() if n not in INSET for poly in ps for ring in poly[:1] for pt in ring]
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    x0, y0 = min(xs), min(ys)
    scale = W / max(max(xs) - x0, max(ys) - y0)
    tf = lambda x, y: ((x - x0) * scale, (y - y0) * scale)
    regions = []
    for name, ps in groups.items():
        polys = shape(ps, tf, TOL * 0.8, MIN_AREA / 4)
        if name in INSET:
            ix = [x for p in polys for r in p for x, _ in r]
            iy = [y for p in polys for r in p for _, y in r]
            dx = (max(xs) - x0) * scale - max(ix) - 20
            dy = 40 - min(iy)
            polys = [[[[round(x + dx, 1), round(y + dy, 1)] for x, y in r] for r in p] for p in polys]
        lx, ly = inner_point([[[tuple(v) for v in r] for r in p] for p in polys])
        regions.append({"name": name, "label": [round(lx, 1), round(ly, 1)], "polygons": polys})
    context = []
    if prov not in METROS:
        for other, f in provinces.items():
            if other not in METROS or other == prov:
                continue
            opts = [project(*pt) for poly in geo_polys(f) for pt in poly[0]]
            cx = sum(x for x, _ in opts) / len(opts)
            cy = sum(y for _, y in opts) / len(opts)
            if min(xs) < cx < max(xs) and min(ys) < cy < max(ys):
                polys = shape(geo_polys(f), tf, TOL * 0.8, MIN_AREA / 4)
                if polys:
                    lx, ly = inner_point([[[tuple(v) for v in r] for r in p] for p in polys])
                    context.append({"name": other, "label": [round(lx, 1), round(ly, 1)], "polygons": polys})
    return {"width": round((max(xs) - x0) * scale, 1), "height": round((max(ys) - y0) * scale, 1),
            "regions": regions, "context": context}


def main(src, src_muni, dst):
    feats = json.load(open(src, encoding="utf-8"))["features"]
    rings_all = []
    for f in feats:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings_all.append([[[project(*pt) for pt in ring] for ring in poly] for poly in polys])
    xs = [x for fr in rings_all for poly in fr for ring in poly for x, _ in ring]
    ys = [y for fr in rings_all for poly in fr for ring in poly for _, y in ring]
    x0, y0 = min(xs), min(ys)
    scale = W / (max(xs) - x0)
    height = (max(ys) - y0) * scale
    out, total = [], 0
    for f, fr in zip(feats, rings_all):
        polys = []
        for poly in fr:
            rings = []
            for i, ring in enumerate(poly):
                pts = [((x - x0) * scale, (y - y0) * scale) for x, y in ring]
                if i == 0 and area(pts) < MIN_AREA:
                    break
                if i > 0 and area(pts) < MIN_AREA:
                    continue
                s = simplify_ring(pts, TOL)
                if len(s) >= 4:
                    rings.append([[round(x, 1), round(y, 1)] for x, y in s])
            if rings:
                polys.append(rings)
        biggest = max((p[0] for p in polys), key=lambda r: area([tuple(v) for v in r]))
        cx, cy = centroid([tuple(v) for v in biggest])
        total += sum(len(r) for p in polys for r in p)
        name = SHORT[f["properties"]["name"]]
        cx, cy = LABEL_FIX.get(name, (cx, cy))
        out.append({"name": name, "full": f["properties"]["name"],
                    "label": [round(cx, 1), round(cy, 1)], "polygons": polys})
    data = {"width": W, "height": round(height, 1),
            "source": "통계청 SGIS 센서스용 행정구역경계(2018), 공공누리 제1유형", "regions": out}
    muni = json.load(open(src_muni, encoding="utf-8"))["features"]
    provinces = {SHORT[f["properties"]["name"]]: f for f in feats}
    data["detail"] = {}
    for prov in PREFIX:
        d = build_detail(muni, provinces, prov)
        if len(d["regions"]) > 1:
            data["detail"][prov] = d
        print(prov, len(d["regions"]), "곳, 점", sum(len(r) for x in d["regions"] for p in x["polygons"] for r in p),
              "· 주변", [c["name"] for c in d["context"]])
    json.dump(data, open(dst, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{len(out)}개 시·도, 점 {total}개, {round(height)}x{W}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
