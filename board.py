"""Publish self-contained, editable decision lists. No network or browser profile access."""
import base64
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import housing
import ledger

ROOT = Path(__file__).resolve().parent
SITES = {"www.wellcee.com": "Wellcee", "www.ehomie.com": "e乡e家", "www.goofish.com": "闲鱼",
         "www.xiaohongshu.com": "小红书", "m.ke.com": "贝壳", "sh.zufun.cn": "租房网",
         "sh.zu.anjuke.com": "安居客", "istay.cn": "iStay"}
IMAGES = {".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp", ".png": "png"}


def photo(root, name):
    path = (root/name).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix.lower() not in IMAGES:
        raise ValueError("图片只能使用本任务目录下的 JPG、WebP 或 PNG")
    if not path.is_file():
        print("缺图，保留原帖入口",name)
        return None
    return "data:image/"+IMAGES[path.suffix.lower()]+";base64,"+base64.b64encode(path.read_bytes()).decode()


def source(p):
    return {"url":ledger.mobile_url(p["url"]), "label":p.get("channel") or SITES.get(urlsplit(p["url"]).hostname,"原帖")}


def rental_data(base, posts, cfg, stamp):
    manifest = base.with_suffix(".photos.json")
    paths = json.loads(manifest.read_text()) if manifest.is_file() else {}
    rows = housing.ranked(posts,cfg,stamp)
    related = {}
    for row in rows:
        p = row["post"]
        if p["review"].get("duplicate"):
            related.setdefault(p["review"]["duplicate"],[]).append(source(p))
    items = []
    for row in rows:
        p = row["post"]
        rev = p["review"]
        if rev.get("duplicate"):
            continue
        key = str(p["id"])
        visual = rev.get("visual") or {}
        state = row["status"]
        if state in ("发布者称已结束","页面已关闭","已租"):
            state = "已出"
        elif state == "已预订":
            state = "他人已订"
        elif row["reason"] or state in ("跳过","暂缓"):
            state = "暂缓"
        elif state == "已询":
            state = "已联系"
        elif state in ("待回访","计划看房","已约"):
            state = "已约" if rev.get("appointment") else "计划看房"
        elif row["lane"] == "旧线索或有变更" and state == "待核":
            state = "需复核"
        photos = [img for f in paths.get(key,[]) if (img := photo(base.parent,f))]
        tags = list(visual.get("tags",[]))
        if rev.get("kitchen"):
            tags = [rev["kitchen"]]+[tag for tag in tags if tag not in ("有灶头","独厨自述")]
        if "独卫待核" in row["warn"]:
            tags.insert(0,"独卫待核")
        at = rev.get("visit_day") or ""
        if rev.get("appointment"):
            at = datetime.fromisoformat(rev["appointment"]).astimezone(ledger.CN).isoformat()[:16]
        item = dict(id=key,name=p["name"],price=p["price"],extra=rev.get("extra"),fee=row["fee_amount"],
                    feeInfo=row["fee"] if row["fee_amount"] is None else None,
                    title=p.get("title"),kind=p.get("kind"),floor=p.get("floor"),area=p.get("area"),
                    travel=row["travel"],minutes=row["minutes_high"],route=row["route"],
                    status=state,at=at,lane=row["lane"],links=[source(p)]+related.get(p["id"],[]),
                    tags=tags,visual=visual,photos=photos,role=row["role"],feedback=rev.get("feedback"),
                    info=rev.get("note") or p.get("description"),problem=row["reason"],warnings=row["warn"],
                    summary=rev.get("brief") or visual.get("decision") or rev.get("note"),
                    lease=row["lease"] if row["transfer"] or row["end"] else p.get("term"),
                    published=row["published"],reply=row["last_reply"],question=row["question"],
                    checked=p.get("last_seen","")[:16].replace("T"," "),origin=rev.get("status_time",""))
        items.append(item)
    # Preserve the engine's ranking inside each action group. Never promote a closed offer.
    def group(item):
        if item["lane"] in ("看房安排","优先确认"):
            return 0
        if item["status"] in ("已联系","未回复","已确认"):
            return 1
        if item["lane"] in ("有路线依据","备选"):
            return 2 if item["photos"] else 3
        return 4 if item["photos"] else 5
    items.sort(key=group)
    return dict(case=base.name,kind="rent",title=cfg.get("board_title",cfg.get("city","")+"找房"),
                date=stamp[:10],summary=cfg.get("summary",""),selected=cfg.get("decision"),
                providers=cfg.get("blocked_providers",[]),domains=cfg.get("blocked_domains",[]),
                ceiling=cfg.get("ceiling"),items=items)


def publish(data, path):
    assets = ROOT/"board"
    page = (assets/"index.html").read_text()
    # Source text, including closing script tags from a listing, is data only.
    payload = json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    page = page.replace("/*STYLE*/",(assets/"style.css").read_text())
    page = page.replace("/*APP*/",(assets/"app.js").read_text()).replace("/*DATA*/",payload)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix(".html.tmp")
    tmp.write_text(page,encoding="utf-8")
    tmp.replace(path)
    return path


def build(base, posts, cfg, stamp):
    return publish(rental_data(base,posts,cfg,stamp),base.parent/"output"/(base.name+".html"))


def trip_data(file):
    trip = json.loads(file.read_text(encoding="utf-8"))
    if (trip.get("kind") != "trip" or not trip["items"]
        or any(not str(item["id"]).isascii() or not str(item["id"]).isdigit()
               or not isinstance(item["duration"],int) or item["day"] not in (1,2,3) for item in trip["items"])
        or len(set(str(item["id"]) for item in trip["items"])) != len(trip["items"])):
        raise ValueError("请使用旅行清单数据")
    return trip


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) != 2:
        sys.exit("用法：python3 board.py examples/beijing.json")
    file = Path(sys.argv[1])
    print(publish(trip_data(file),ROOT/"private"/"output"/(file.stem+".html")))
