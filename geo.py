"""Approximate public listing pins; optional on-demand walking or cycling routes."""
import json
import subprocess
import time
from pathlib import Path
import ledger


def convert(points, fn):
    if not points:
        return []
    script = """const convert=require('coordtransform')[process.argv[1]];
    const points=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(points.map(([lat,lon])=>convert(lon,lat).reverse())))"""
    return json.loads(subprocess.check_output(["node", "-e", script, fn],
                      input=json.dumps(points), text=True, cwd=Path(__file__).parent))


def locate(posts, cfg):
    posts = list(posts)
    # Wellcee's public pins aligned with BD-09 on three comparison landmarks in Shanghai.
    convert_rows = []
    for p in posts:
        pin = next((v for k,v in cfg.get("landmarks", {}).items() if k in p["name"]), None)
        if pin:
            p["point"], p["precision"] = pin, "小区参考点"
        elif p.get("point") and "www.wellcee.com/" in p["url"]:
            convert_rows.append(p)
            p["precision"] = "换算估点"
        elif p.get("point"):
            p["precision"] = "来源粗略标点"
    for p, coord in zip(convert_rows, convert([p["point"] for p in convert_rows], "bd09togcj02")):
        p["point"] = coord
    return posts


def links(points, mode):
    if mode == "ebike":
        mode = "bike"  # Reuse only the distance and road geometry, never a motor route.
    coords = [f"{lon:.6f},{lat:.6f}" for lat,lon in convert(points, "gcj02towgs84Exact")]
    for src in coords[:-1]:
        yield f"https://routing.openstreetmap.de/routed-{mode}/route/v1/driving/{src};{coords[-1]}?overview=false&steps=true"


def estimate(path, mode, cfg):
    padding = cfg.get("buffer", [2, 5] if mode in ("bike","ebike") else [0, 4])
    gaps = sum(path["gaps"])
    def window(minutes):
        return [max(1, int(minutes + gaps/75 + .5) + n) for n in padding]
    low, high = window(path["seconds"]/60)
    roads = "、".join(dict.fromkeys(path["roads"]))
    label = "骑行" if mode == "bike" else "步行"
    segment = f"{label}段 {path['seconds']/60:.1f} 分钟"
    if mode == "ebike":
        speed = cfg.get("ebike_kmh",18)
        if type(speed) not in (int,float) or not 0 < speed <= 25:
            raise ValueError("请设置合理的电动车平均时速（0–25 km/h）")
        minutes = path["metres"] * .06 / speed
        label = "电动车"
        segment = f"按均速 {speed} 公里/小时估计路上 {minutes:.1f} 分钟，自行车含预留约 {low}–{high} 分钟"
        low, high = window(minutes)
    return dict(low=low, high=high, label=label, detail=(
        f"{roads or '无路名'}，路网 {path['metres']} 米，{segment}，"
        f"两端标点与道路相距合计约 {gaps} 米。"))


def with_routes(posts, cfg, cache):
    rows = locate(posts, cfg)
    mode = cfg.get("mode")
    usable = [p for p in rows if p.get("point")]
    if usable and cache and cfg.get("point") and mode in ("bike", "foot", "ebike"):
        coords = [p["point"] for p in usable] + [cfg["point"]]
        for p, url in zip(usable, links(coords, mode)):
            if url in cache:
                p["commute"] = estimate(cache[url], mode, cfg)
    return rows


def route(points, mode, cache):
    """Explicit public landmark checks only. No request on scan/report."""
    if mode not in ("bike","foot","ebike") or not 2 <= len(points) <= 7:
        raise ValueError("一次指定 1 至 6 个地点及终点")
    for url in dict.fromkeys(links(points, mode)):
        if url not in cache:
            time.sleep(1.1)
            obj = json.loads(subprocess.check_output(
                ["curl", "-fsS", "--max-time", "15", "-A", "FindNear/0.1 (personal apartment route check)", url]
            ))
            r = obj["routes"][0]
            way = obj["waypoints"]
            cache[url] = dict(time=ledger.now(), metres=round(r["distance"]), seconds=r["duration"],
                              gaps=[round(w["distance"]) for w in way],
                              roads=[s["name"] for s in r["legs"][0]["steps"] if s["name"]])
        yield url,cache[url]
