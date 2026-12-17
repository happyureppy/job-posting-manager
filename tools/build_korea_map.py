"""시·도 경계(GeoJSON)를 프로그램에 넣을 작은 지도 데이터(korea_map.json)로 줄인다.

원자료: 통계청 SGIS 센서스용 행정구역경계 2018 (공공누리 제1유형)
        https://github.com/southkorea/southkorea-maps  kostat/2018/json/skorea-provinces-2018-geo.json
실행:   python tools/build_korea_map.py <skorea-provinces-2018-geo.json> src/qtui/korea_map.json
"""
import json
import math
import sys

SHORT = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
         "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
         "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전라남도": "전남", "경상북도": "경북",
         "경상남도": "경남", "제주특별자치도": "제주"}
W = 1000                  # 지도 폭(가로) 좌표
# 무게중심에 글자를 두면 겹치는 곳: 손으로 옮긴 글자 위치 (지도 좌표)
LABEL_FIX = {"경기": (372, 128)}
TOL = 1.1                 # 단순화 허용 오차 (지도 좌표 단위)
MIN_AREA = 40.0           # 이보다 작은 섬은 뺀다 (지도 좌표 단위의 넓이)


def project(lon, lat, lat0=36.0):
    return lon * math.cos(math.radians(lat0)), -lat


def dp(points, tol):
    """Douglas-Peucker 단순화 (반복문)."""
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
    """닫힌 고리는 처음 점에서 가장 먼 점으로 둘로 나눠 각각 단순화한다 (처음=끝이라 그대로는 안 됨)."""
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


def main(src, dst):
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
                    break                       # 작은 섬
                if i > 0 and area(pts) < MIN_AREA:
                    continue                    # 작은 구멍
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
    json.dump(data, open(dst, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{len(out)}개 시·도, 점 {total}개, {round(height)}x{W}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
