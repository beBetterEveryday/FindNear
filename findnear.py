"""Assistant-operated shortlist. Run python3 findnear.py -h."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

import collect
import channels
import housing
import ledger
import sources
import geo
import signals
import comfort
import board

BASE = Path(__file__).resolve().parent / "private"
GROUPS = ("看房安排","优先确认","备选","有路线依据","扩围待实测","待询价","待查路线",
          "位置待核","等待通勤终点","暂缓","旧线索或有变更","暂不推进")


def safe(s):
    return re.sub(r"([\\\[\]*_<>|#])", r"\\\1", " ".join(str(s).split()))


def render(posts, cfg, stamp, short=False):
    rows = housing.ranked(posts, cfg, stamp)
    title = cfg.get("target") or "待提供公司附近的站点或路口"
    lines = ["# 找房清单 · " + safe(title), "", "中国时间 " + stamp[:16].replace("T"," ") +
             " · " + str(len(rows)) + " 条记录 · 页面可读不代表可租。", "",
             safe(cfg.get("summary", "只做转租线索收集。暂未设置通勤终点，不作个性化推荐。")), "",
             "直线距离按网页标点估算，未核实具体门址。价格为标价，未知费用不按零收费承诺。", ""]
    chosen = cfg.get("decision")
    if chosen:
        lines[0] = "# 找房已完成 · " + safe(title)
        lines[1:1] = ["",f'已定下{safe(chosen["name"])}，月租 {chosen["price"]} 元，一次性中介费 {chosen["fee"]} 元。以下为历史线索，未重新确认余房。']
        if short:
            lines = lines[:4]
            if cfg.get("board_file"):
                lines.append('[查看房源、安排与对比]('+cfg["board_file"]+')')
            return "\n".join(lines)+"\n"
    if cfg.get("board_file"):
        lines[1:1] = ["","[打开互动清单]("+cfg["board_file"]+")"]
    feedback = [r for r in rows if r["post"]["review"].get("feedback")]
    if feedback:
        lines += ["## 最新跟进", ""]
        for r in sorted(feedback,key=lambda r:r["lane"]!="看房安排"):
            p = r["post"]
            rev = p["review"]
            price = str(p["price"])+" 元" if p["price"] else "价格待问"
            lines.append(f'- **{r["status"]}**　[{safe(p["name"])} {price}]({ledger.mobile_url(p["url"])}) · {safe(rev["feedback"])}')
        lines += [""]
    if cfg.get("value_rent"):
        lines += ["## 价格怎么比", "", safe(comfort.benchmark(rows,cfg)), "",
                  "优先看大床摆下后仍有过道、淋浴不挤的非一楼房间。用 " + str(cfg["value_rent"]) +
                  " 元作比较起点。通勤短、独厨、灶头、阳台、明亮加分。只看出灶头不能证明燃气可用，照片不证明独享或实际面积。", ""]
    if short:
        lines[0] = "# 看房与跟进 · " + safe(title)
        backups = [r for r in rows if r["lane"]=="备选" and r["transfer"]
                   and not (cfg.get("value_rent") and comfort.poor_fit(r["post"],cfg))
                   and (r["end"] or "写「" in r["lease"])]
        rows = [r for r in rows if r["lane"] in ("看房安排","优先确认")]
        rows.sort(key=lambda r:r["lane"]!="看房安排")
        if rows:
            lines += ["| 原帖 | 标价/月 | 通勤估算 | 发布或建帖线索 | 先核实什么 |",
                      "|---|---:|---|---|---|"]
            for r in rows:
                p = r["post"]
                issue = p["review"].get("feedback") or (p["review"].get("visual") or {}).get("decision") or p["review"].get("brief") or "，".join(r["warn"]) or "入住时间和费用"
                created = r["published"]
                lines.append(f'| [{p["id"]} {safe(p["name"])}]({ledger.mobile_url(p["url"])}) | {p["price"]} 元 | {safe(r["travel"])} | {safe(created)} | {safe(issue)} |')
            lines += [""]
    if not rows:
        lines.append("暂无符合条件的优先项，请复查完整清单。" if short else "还没有收录房源。")
    for lane in GROUPS:
        group = [r for r in rows if r["lane"] == lane]
        if not group:
            continue
        lines += ["## %s · %s"%(lane,len(group)), ""]
        for row in group:
            p = row["post"]
            rev = p["review"]
            kind = p.get("kind") or "类型待核"
            label = safe(f"{p['district']} {p['name']}" if "district" in p else p["name"])
            amount = str(p["price"]) + " 元/月" if p["price"] is not None else "月租待问"
            if rev.get("extra") is not None:
                amount += " + 固定费 %s 元/月"%rev["extra"]
            lines += [f"### {p['id']:03} · [{label}]({ledger.mobile_url(p['url'])}) · {amount}", "",
                      " · ".join(map(safe, (row["travel"], kind, row["role"], row["fee"], row["status"]))), ""]
            if rev.get("feedback"):
                lines += ["- 最新反馈　"+safe(rev["feedback"])]
            if rev.get("visit_day"):
                lines += ["- 计划看房日期　"+rev["visit_day"]+"，未记录具体时间"]
            if p.get("channel"):
                lines += [f'- {p["channel"]}原题　{safe(p["title"])}']
            lines += ["- "+safe(note) for note in comfort.notes(p)]
            lines += ["- 发布时间　" + safe(row["published"]),
                      "- 发布者最近评论　" + safe(row["last_reply"])]
            if row["transfer"] or p.get("end") or p.get("reply_lease") or p.get("profile_lease") or p.get("body_lease"):
                lines += ["- 剩余租期　" + safe(row["lease"])]
            if p.get("start"):
                lines += ["- 页面起租日　"+safe(p["start"])]
            if p.get("error"):
                lines += ["- 本轮未复查成功，以下为上次读取结果"]
            if row["reason"]:
                lines += ["- 不推进原因　" + safe("，".join(row["reason"])), ""]
                continue
            details = []
            if p.get("floor"):
                details.append("楼层栏 " + str(p["floor"]))
            if p.get("term"):
                details.append("页面标为" + p["term"])
            if p.get("area"):
                details.append("标注 " + str(p["area"]) + "㎡，可能为整套")
            if details:
                lines += ["- " + safe(" · ".join(details))]
            if row["route"]:
                lines += ["- 通勤依据　" + safe(row["route"])]
            if rev.get("appointment") and row["status"] in ("已约","需复核","待回访"):
                lines += ["- 约看记录　" + safe(rev["appointment"])]
            if rev.get("note"):
                lines += ["- 核对笔记　" + safe(rev["note"])]
            if row["warn"]:
                lines += ["- 留意　" + safe("，".join(row["warn"]))]
            if p.get("active_label"):
                lines += ["- 账号活跃　"+safe(p["active_label"])]
            elif p.get("login"):
                lines += ["- 页面账号登录日　" + safe(p["login"])]
            if not short:
                lines += ["- 首次发现　" + p["first_seen"][:16].replace("T"," ") +
                          " · 上次读取　" + p["last_seen"][:16].replace("T"," ")]
            if not chosen and row["status"] in ("待核","需复核") and lane not in ("旧线索或有变更","待查路线"):
                lines += ["", "> " + safe(row["question"])]
            lines += [""]
    if short and backups:
        lines += ["## 有余期线索的备选", ""]
        for r in backups[:3]:
            p = r["post"]
            label = f'{p["id"]} {p["name"]} · {p["price"]} 元/月'
            lines += [f'**[{safe(label)}]({ledger.mobile_url(p["url"])})** · {safe(r["travel"])} · {safe(r["status"])}', "",
                      "- 剩余租期　"+safe(r["lease"]),"- 发布时间　"+safe(r["published"]),
                      "- 发布者最近评论　"+safe(r["last_reply"]),
                      "- 留意　"+safe(p["review"].get("note") or "，".join(r["warn"])),""]
            if r["status"] == "待核":
                lines += ["> "+safe(r["question"]),""]
    if short and cfg.get("followup") and rows:
        lines += ["## 对方确认还在后，再问续租", "", "> " + safe(cfg["followup"]), ""]
        if cfg.get("city") == "上海":
            lines += ["租期可协商。优先续租与原价续租是两件事。请产权人或经核实有权签约的一方书面确认转租、续期、价格及费用。参见[《民法典》第 705、716、717、734 条](https://www.samr.gov.cn/zw/zfxxgk/fdzdgknr/bgt/art/2023/art_60fb3863b7364b759123a42d1df568ca.html)及[《上海市住房租赁条例》](https://www.shanghai.gov.cn/bzxzlzfjbzcsjzc/20230418/8a0798aa5f444182a33065910f5b272c.html)。", ""]
    lines += ["## 时间和位置依据", "",
              "发布时间只取可核的原帖时间。Wellcee 的网页日期会随读取变化，编号时间仅推测初次建帖日，不能证明实际发布或重新上架时间。公开页未提供评论时，无法判断作者是否回复。租期天数按中国日期相减，不含结束日，页面租期需对照原合同。", ""]
    if cfg.get("method"):
        lines.extend([safe(cfg["method"]), ""])
    lines += ["路线参考 [OSRM](https://routing.openstreetmap.de/about.html) · © [OpenStreetMap 贡献者](https://www.openstreetmap.org/copyright) · [纠正地图](https://www.openstreetmap.org/fixthemap)", ""]
    if cfg.get("reference"):
        lines.extend(["- [通勤终点参考](" + cfg["reference"] + ")"])
    if cfg.get("place_sources"):
        for place, src in cfg["place_sources"].items():
            if any(place in row["post"]["name"] for row in rows):
                ref = f"[{safe(place)}]({src})" if src.startswith("https://") else safe(place + " · " + src)
                lines += ["- " + ref]
    return "\n".join(lines) + "\n"


def write(path, body):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(path)


def browser_report(db, rows, cfg, stamp):
    lines = ["# 小红书和闲鱼 · 找房记录", "", "上海时间 " + signals.display(stamp)[:16] +
             " 生成。下面的时间以各次实际查阅为准。询问稿不会自动发送。", "",
             "原帖链接去除了登录和分享参数。打不开时可在对应应用搜原题，结合小区、楼层和价格核对。", ""]
    items = [r for r in housing.ranked(rows,cfg,stamp) if r["post"].get("channel")]
    related = {}
    for r in items:
        p = r["post"]
        if p["review"].get("duplicate"):
            related.setdefault(p["review"]["duplicate"],[]).append(p)
    groups = GROUPS
    for site in channels.SITES:
        subset = [r for r in items if r["post"]["channel"]==site]
        counts = [f'{lane} {sum(r["lane"]==lane for r in subset)}' for lane in groups if any(r["lane"]==lane for r in subset)]
        lines += [f'- {site}　共核录 {len(subset)} 条' + ("，" + "，".join(counts) if counts else "，实际检索进度见下方")]
    lines += ["","闲鱼的「来过」是账号活动。近几天筛选只记录该次搜索是否命中，不证明首次发布时间或仍在出租。",""]
    for lane in groups:
        if not any(r["lane"]==lane for r in items):
            continue
        lines += ["## "+lane,""]
        for r in items:
            if r["lane"] != lane:
                continue
            p = r["post"]
            rev = p["review"]
            amount = str(p["price"])+" 元/月" if p["price"] else "价格待问"
            if rev.get("extra") is not None:
                amount += f' + 固定费 {rev["extra"]} 元/月'
            lines += [f'### {p["id"]} · {safe(p["name"])} · {amount} · {r["travel"]}',"",
                      f'[{p["channel"]} · {safe(p["title"])}]({ledger.mobile_url(p["url"])}) · {safe(r["role"])} · {safe(r["fee"])} · {r["status"]}',"",
                      "- 发布　"+safe(r["published"]),"- 作者最新回复　"+safe(r["last_reply"])]
            if p.get("active_label"):
                lines += ["- 账号活跃　"+safe(p["active_label"])]
            if rev.get("feedback"):
                lines += ["- 最新反馈　"+safe(rev["feedback"])]
            for ref in related.get(p["id"],[]):
                lines += [f'- 同房线索　[{ref["channel"]} · {safe(ref["title"])}]({ledger.mobile_url(ref["url"])})']
            lines += ["- "+safe(note) for note in comfort.notes(p)]
            if r["transfer"] or r["end"]:
                lines += ["- 剩余租期　"+safe(r["lease"])]
            if r["reason"]:
                lines += ["- 已排除　"+safe("，".join(r["reason"])),""]
                continue
            lines += ["- "+safe(rev.get("note") or p.get("description","") or "信息待核")]
            if r["warn"]:
                lines += ["- "+safe("，".join(r["warn"]))]
            if r["route"]:
                lines += ["- "+safe(r["route"])]
            if r["status"] == "待核" and lane!="旧线索或有变更":
                lines += ["","> "+safe(r["question"])]
            lines += [""]
    lines += ["## 两站检索入口和上次进度","","先按小区查，再看最新发布。核录数只统计选读记录，生成链接不会更新检索时间。","",
              "| 渠道 | 关键词 | 上次查阅（上海时间） |","|---|---|---|"]
    for site,query,url,status in channels.queue(db,cfg):
        lines += [f"| {site} | [{safe(query)}]({url}) | {safe(status)} |"]
    lines += ["",safe(cfg.get("method","")),"","路线参考 [OSRM](https://routing.openstreetmap.de/about.html) · © [OpenStreetMap 贡献者](https://www.openstreetmap.org/copyright) · [纠正地图](https://www.openstreetmap.org/fixthemap)",""]
    for place,src in cfg.get("place_sources",{}).items():
        if src.startswith("https://") and any(place in r["post"]["name"] for r in items):
            lines += [f"- [{safe(place)}参考点]({src})"]
    return "\n".join(lines)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    active = BASE / "active"
    parser.add_argument("--case", default=active.read_text().strip() if active.exists() else "search", help="private/ 下的任务名")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan").add_argument("--limit", type=int, default=8)
    commands.add_parser("check").add_argument("--limit", type=int, default=8)
    commands.add_parser("add").add_argument("url", nargs="+")
    commands.add_parser("refresh").add_argument("ids", nargs="+", type=int)
    commands.add_parser("import-json").add_argument("file", type=Path)
    commands.add_parser("channels",help="显示两站检索入口，或核录浏览器选读结果").add_argument("file",nargs="?",help="JSON 文件，- 表示标准输入")
    commands.add_parser("report")
    commands.add_parser("inspect").add_argument("url")
    route = commands.add_parser("route")
    route.add_argument("mode", choices=["foot","bike","ebike"])
    route.add_argument("ids", type=int, nargs="+")
    commands.add_parser("show").add_argument("ids", nargs="*", type=int)
    commands.add_parser("history").add_argument("id", type=int)
    update = commands.add_parser("update")
    update.add_argument("id", type=int)
    update.add_argument("json")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.case):
        parser.error("任务名仅支持英文、数字、下划线和短线")
    base = BASE / args.case
    if not base.with_suffix(".json").is_file():
        parser.error("未找到任务配置，请先复制 example.json 到 private/<任务名>.json")
    cfg = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
    out = base.with_suffix(".paths.json")
    cache = json.loads(out.read_text()) if out.exists() else {}
    db = ledger.connect(base.with_suffix(".db"))
    cmd = args.command
    if cfg.get("decision") and cmd in ("scan","check","refresh"):
        print("本次已选定住房，未联网刷新。使用 report 可查看历史清单。")
        return
    if cmd == "inspect":
        link = ledger.canonical(args.url)
        if ledger.blocked_provider(dict(url=link),cfg) or ledger.excluded(db,dict(url=link),cfg):
            print("已屏蔽该来源")
            return
        page = sources.fetch(link)
        data = sources.forum_evidence(link,page,cfg) if sources.check_page(link)==sources.V else sources.detail(link,page,cfg)
        print("已屏蔽该来源" if ledger.blocked_provider(data,cfg) else ledger.dump(data))
        return
    if cmd in ("scan","check"):
        if not 0 <= args.limit <= 40:
            parser.error("详情读取上限须为 0 到 40")
        if cmd == "check":
            cards, changes = collect.check(db, cfg, args.limit)
            write(base.with_suffix(".changes.json"), ledger.dump(dict(time=ledger.now(),changes=changes)))
            print("新增、变化或读取异常", len(changes))
        else:
            cards = collect.scan(db, cfg, args.limit)
        if cards or cmd=="scan":
            write(base.with_suffix(".cards.json"), ledger.dump(cards))
    elif cmd == "channels":
        if args.file:
            batch = json.load(sys.stdin) if args.file=="-" else json.loads(Path(args.file).read_text(encoding="utf-8"))
            for run in batch if isinstance(batch,list) else [batch]:
                print(run["channel"],run["state"],channels.record(db,cfg,run))
        else:
            for site,query,url,status in channels.queue(db,cfg):
                print(site, query, status, url)
    elif cmd == "add":
        collect.refresh(db, [ledger.canonical(x) for x in args.url],cfg=cfg)
    elif cmd == "refresh":
        posts = {p["id"]:p["url"] for p in ledger.records(db)}
        collect.refresh(db, [posts[i] for i in args.ids],cfg=cfg)
    elif cmd == "import-json":
        batch = json.loads(args.file.read_text(encoding="utf-8"))
        if not isinstance(batch,list) or not all(isinstance(row,dict) for row in batch):
            raise ValueError("请导入房源对象数组")
        for row in batch:
            with db:
                if ledger.excluded(db,row,cfg):
                    continue
            allowed = {"city","district","url","name","price","description","point","kind","area","start","end","tags","deposit","floor","closed","term","published","modified","comments"}
            post = {k:v for k,v in row.items() if k in allowed}
            evidence_only = bool(set(post)&{"comments","published","modified"}) and not (set(post)-{"url","comments","published","modified"})
            if post.get("published"):
                post["published_source"]="导入的原帖时间"
            for key in ("description","name","tags","district"):
                if key in post:
                    post[key] = sources.redact(post[key])
            print(*ledger.save(db,post,evidence_only=evidence_only))
    elif cmd == "update":
        patch = json.loads(args.json)
        if "minutes" in patch:
            if not cfg.get("target"):
                raise ValueError("请先指定通勤终点")
            patch["target"] = cfg["target"]
            patch["mode"] = cfg.get("mode")
        ledger.review(db,args.id,patch)
    elif cmd == "history":
        for entry in db.execute("SELECT * FROM history WHERE id=? ORDER BY rowid",(args.id,)):
            print(dict(entry))
        return
    elif cmd == "route":
        records=list(ledger.records(db))
        hidden=ledger.hidden_urls(records,cfg)
        items={p["id"]:p for p in geo.locate(records,cfg) if p["url"] not in hidden}
        points=[items[i]["point"] for i in args.ids]+[cfg["point"]]
        for link, data in geo.route(points,args.mode,cache):
            print(link, data)
            write(out, ledger.dump(cache))
        print("© OpenStreetMap 贡献者 https://www.openstreetmap.org/copyright · https://www.openstreetmap.org/fixthemap")
    elif cmd == "show":
        for entry in housing.ranked(geo.with_routes(ledger.records(db),cfg,cache), cfg, ledger.now()):
            if not args.ids or entry["post"]["id"] in args.ids:
                print(ledger.dump(entry))
        return
    out = base.with_suffix(".md")
    rows = geo.with_routes(ledger.records(db),cfg,cache)
    stamp = ledger.now()
    output = board.build(base, rows, cfg, stamp)
    cfg["board_file"] = "output/"+output.name
    print("互动清单",output)
    appendix=base.with_suffix(".appendix.md")
    write(out, render(rows, cfg, stamp) + (appendix.read_text(encoding="utf-8") if appendix.is_file() else ""))
    write(base.with_suffix(".short.md"), render(rows, cfg, stamp, short=True))
    if cfg.get("browser_queries") or any(row.get("channel") for row in rows):
        report = base.with_suffix(".channels.md")
        write(report, browser_report(db,rows,cfg,stamp))
        print("小红书、闲鱼需浏览器查阅，检索记录和入口",report)
    print(out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        sys.exit("未完成，请复核输入或来源：" + str(exc))
