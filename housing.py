"""Commute-first ranking. Never infer availability from listing metadata."""
import math
import re
import signals
import comfort
import ledger
from datetime import datetime, timedelta, date


def km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, [*a, *b])
    h = math.sin((lat1-lat2)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon1-lon2)/2)**2
    return round(12742 * math.asin(math.sqrt(h)), 2)


def analyze(p, cfg, stamp):
    t = datetime.fromisoformat(stamp)
    rev = p["review"]
    s = " ".join((p["name"], p.get("tags", ""), p.get("description", "")))
    price = p["price"] + (rev.get("extra") or 0) if p["price"] is not None else None
    status = rev.get("status", "待核")
    when = datetime.fromisoformat(rev.get("status_time", stamp))
    if status == "已约" and datetime.fromisoformat(rev["appointment"]) <= t:
        status = "待回访"
    if status == "计划看房" and rev["visit_day"] < t.date().isoformat():
        status = "待回访"
    if status == "已确认" and t-when > timedelta(hours=24):
        status = "需复核"
    if status == "已询" and t-when > timedelta(hours=24):
        status = "未回复"
    drop, warn = [], []
    lease, end = signals.lease(p,cfg,t.date())
    published, last_reply = signals.timeline(p)
    state = p.get("signal")
    if state == "已结束":
        status = "发布者称已结束"
        drop.append("发布者"+p.get("signal_kind","")+"明确称已出或已租，"+signals.event_time(p,"signal_at"))
    elif state in ("状态冲突","已预订") or p.get("profile_closed"):
        status = "需复核"
        warn.append(state or "简介疑似已租，须核对是否本房")
    if p.get("closed"):
        status = "页面已关闭"
    if state == "可租线索":
        warn.append("发布者提到仍可租，需再确认当前状态")
    if "日期冲突" in lease:
        warn.append("两处租期冲突")
    if rev.get("status") in ("已租", "跳过") or p.get("closed"):
        drop.append(rev.get("note") or "已结束或主动跳过")
    if rev.get("status") == "已预订":
        drop.append("已有人预订，若取消再复核")
    if rev.get("duplicate"):
        drop.append("与 #%s 重复" % rev["duplicate"])
    if cfg.get("city") and p["city"] != cfg["city"]:
        drop.append("其他城市")
    if end and date.fromisoformat(end) < t.date():
        drop.append("租期已到")
    if price is None:
        warn.append("月租未披露")
    elif cfg.get("ceiling") and price > cfg["ceiling"]:
        drop.append("超过预算上限")
    if cfg.get("kind") and p.get("kind") and cfg["kind"] != p["kind"]:
        drop.append("页面标为" + p["kind"])
    if p["city"] == "上海" and re.search("城投宽庭|保租房转租|保障性租赁住房转租", s) and "转租" in s:
        drop.append("疑似保租房，暂停私转，向运营方核实")
    if cfg.get("latest") and p.get("start") and p["start"] > cfg["latest"]:
        drop.append("晚于最晚入住日期")
    if cfg.get("earliest") and end and end < cfg["earliest"]:
        drop.append("租期早于入住窗口结束")
    floor = str(p.get("floor") or "")
    if cfg.get("no_first"):
        if re.fullmatch(r"(?:0?1|一)(?:楼|层|F)?(?:/\d+)?",floor.strip(),re.I) or re.search(r"(?:位于|楼层[：:]?|房子在)\s*(?:一|1)[楼层]",s):
            drop.append("一楼")
        elif not floor.isdigit() or int(floor) > 100:
            warn.append("楼层待核")
    if cfg.get("bath"):
        if re.search("共用厨卫|厨卫共用|共用(?:厨房[和、及])?卫生间|合用卫生间|公共(?:卫生间|厕所)|卫生间[^，。；]{0,8}(?:共用|公用|合用)|无独卫|没有独卫",re.sub("不(?:用|需|需要)?共用|非共用|不用合用","独用",s)):
            drop.append("出现共卫说明")
        elif not re.search("独卫|独立卫|独用卫|独立厨卫|厨卫独用|卫生间独用|独立的卫生间",s):
            warn.append("独卫待核")
    if "非对应房间" in (rev.get("visual") or {}).get("tags",[]) and cfg.get("bath") and "独卫待核" not in warn:
        warn.append("独卫待核")
    if cfg.get("large_bed"):
        if not re.search(r"双人床|大床|1\.[58]\s*米.{0,3}床",s):
            warn.append("双人床待核")
    if p.get("term") == "短租":
        warn.append("标为短租，核实续租条件")
    if re.search("租金会有增加|续租涨价|到期涨价", s):
        warn.append("提到续租涨价")
    if re.search("仅女生|限女生|限男生", s):
        warn.append("有入住人限制")
    if "隔断房" in s or "大北厅" in s:
        warn.append("核原始用途与分隔")
    if cfg.get("need_until") and end and end < cfg["need_until"]:
        warn.append("现租期不足，须核实能否重签")
    if cfg.get("kind") and not p.get("kind"):
        warn.append("整合租待核")
    for k in cfg.get("avoid", []):
        if k in s:
            warn.append("核查原文「%s」"%k)
    if re.search(r"(另收|收取|固定比例|每月有).{0,8}(管理费|服务费)",s):
        warn.append("另有管理或服务费用")
    if re.search("公寓管家|多套房源|青年社区|批量出租|不同户型|带看费|加微看|中介发布|专注.{0,30}租赁|租房多年", s):
        warn.append("有机构或导流线索，核身份")
    if "水电全包" in s and re.search(r"电.{0,4}\d.{0,5}(度|元)", s):
        warn.append("水电表述可能冲突")
    if p.get("kind") == "合租" and re.search("独厨独卫|一室户|独立厨房",s):
        warn.append("核查是否分隔或共用入户")
    if p.get("start") and (t.date()-date.fromisoformat(p["start"])).days > 30:
        warn.append("起租日已过30天，需问余期")
    if p.get("login") and (t.date()-date.fromisoformat(p["login"])).days > 7:
        warn.append("账号超过7天未见登录")
    if t-datetime.fromisoformat(p["last_seen"]) > timedelta(hours=48):
        warn.append("超过48小时未复查网页")
    recent = state=="可租线索" and p.get("signal_at") and (
        0 <= (t.date()-date.fromisoformat(p["signal_at"][:10])).days <= 2)
    stale_lead = not recent and t - datetime.fromisoformat(p["changed"]) > timedelta(days=7)
    created = p.get("published") or p.get("estimated_created")
    old_post = created and (t.date()-date.fromisoformat(created[:10])).days>30 and not recent
    if old_post and status not in ("已约","已确认"):
        warn.append(("发帖" if p.get("published") else "编号推测建帖") + "超过30天，缺少近期可租证据")
    if stale_lead and status not in ("已约","已确认"):
        warn.append("已观察超过7天，缺少新的有效性证据")
    if rev.get("recheck") or p["error"]:
        warn.append("信息变化或未能重新读取")
        if status in ("已确认", "已约"):
            status = "需复核"
    role = rev.get("role") or ("自述转租" if p.get("profile_transfer") or re.search("转租|个人直转|急转", s) else "自述直租" if "房东直租" in s else "待问身份")
    transfer = bool("转租" in role or p.get("profile_transfer") or re.search("转租|个人直转|急转|剩余租期",s))
    amount = rev.get("fee") if type(rev.get("fee")) in (int, float) else None
    fee = rev.get("fee") or ("原帖称免中介费" if re.search(
        r"(?:免|没有|不收取|无|不收|没有收取|不需要|不需要支付|不会收取)中介费|中介费[：:\s]*0元", s) else "中介费待核")
    if amount is not None:
        fee = f"一次性中介费 {amount} 元" if amount else "已确认免中介费"
    if cfg.get("personal_only") and role in ("经纪", "机构"):
        drop.append("非个人")
    distance = km(cfg["point"], p["point"]) if cfg.get("point") and p.get("point") else None
    path = p.get("commute")
    manual = rev.get("target") == cfg.get("target") and rev.get("mode") == cfg.get("mode")
    minutes = rev.get("minutes") if manual else None
    route = rev.get("route","") if minutes else ""
    if minutes:
        travel = f"{minutes} 分钟"
        path = None
    elif path:
        minutes = path["low"]
        travel = f'{path["label"]}约 {minutes}–{path["high"]} 分钟'
        route = path["detail"]
    if minutes and cfg.get("max_minutes"):
        if minutes > cfg["max_minutes"] + cfg.get("commute_margin",0):
            drop.append("估算超过通勤上限")
        elif minutes > cfg["max_minutes"]:
            warn.append("超出理想通勤，扩围待实测")
        elif path and path["high"] > cfg["max_minutes"]:
            warn.append("通勤可能超时，先校准出入口")
    if cfg.get("target") and distance is not None and cfg.get("max_km") and distance > cfg["max_km"]:
        drop.append("超出直线范围")
    if not cfg.get("target"):
        distance, minutes = None, None
        lane, travel = "等待通勤终点", "未定位"
    elif minutes:
        lane = "有路线依据"
    elif distance is not None:
        lane, travel = "待查路线", "约 %.1f 公里直线"%distance
    else:
        lane, travel = "位置待核", "未定位"
    if rev.get("tier") == "优先" and minutes and not rev.get("recheck") and not p["error"]:
        lane = "优先确认"
    elif rev.get("tier") == "备选" and minutes:
        lane = "备选"
    if minutes and cfg.get("max_minutes") and minutes > cfg["max_minutes"]:
        lane = "扩围待实测"
    if price is None:
        lane = "待询价"
    if status not in ("已约","已确认") and (
        old_post or state in ("状态冲突","已预订") or p.get("profile_closed") or "日期冲突" in lease
        or (not recent and p.get("login") and (t.date()-date.fromisoformat(p["login"])).days>14)
        or (p.get("start") and (t.date()-date.fromisoformat(p["start"])).days>30)
        or t-datetime.fromisoformat(p["last_seen"])>timedelta(hours=48)
        or rev.get("recheck") or p["error"] or status in ("未回复","需复核") or stale_lead
    ):
        lane = "旧线索或有变更"
    if rev.get("status") == "暂缓":
        lane = "暂缓"
    elif status in ("计划看房","待回访","已约"):
        lane = "看房安排"
    if drop:
        lane = "暂不推进"
    terms = "是和房东重签还是承接原合同" if transfer else "跟谁签、最短租多久"
    question = (f"你好，请问{p['name']}标价{p['price']}元的原房还在吗？" if price is not None
                else f"你好，请问{p['name']}这间还在吗？月租多少？")
    question += cfg.get("ask", "") + f"请问{terms}？"
    if "独卫待核" in warn:
        question += "卫生间是这间独用的吗？"
    if "楼层待核" in warn:
        question += "在几楼？"
    if cfg.get("large_bed"):
        question += "床宽和卧室实际面积是多少？"
    if rev.get("extra") is None:
        question += "另收哪些固定费用或一次性费用？"
    question += "方便提供最近的小区门吗？"
    if not rev.get("recheck"):
        question = rev.get("question") or question
    if transfer and not re.search(r"原合同到|哪天到期|到期日|租到哪",question):
        question += f"原合同是{end}到期吗？" if end else "原合同哪天到期？"
    if transfer and "续" not in question:
        question += "到期能和房东原价续签吗？"
    key = (minutes if minutes else 10**6, distance if distance is not None else 10**6,
           "独卫待核" in warn, "核原始用途与分隔" in warn, "双人床待核" in warn,
           "转租" not in role, not bool(p.get("last_reply") and 0 <= (t.date()-date.fromisoformat(p["last_reply"][:10])).days <= 1),
           abs(price-cfg.get("preferred",0)) if price is not None else 10**6, p["id"])
    if cfg.get("value_rent"):
        tags = set((rev.get("visual") or {}).get("tags",[]))
        poor_fit = comfort.poor_fit(p,cfg)
        if lane == "优先确认" and (not tags or "独卫待核" in warn or poor_fit):
            lane = "备选"
        key = (poor_fit, -comfort.grade(p,cfg,minutes,warn,fee)) + key
    return dict(post=p, lane=lane, travel=travel, route=route, sort=key, role=role, fee=fee, status=status, warn=warn,
                fee_amount=amount, minutes_high=path["high"] if path and minutes else minutes,
                reason=drop, question=question, transfer=transfer, lease=lease, end=end,
                published=published, last_reply=last_reply)


def ranked(posts, cfg, stamp):
    posts = list(posts)
    hidden = ledger.hidden_urls(posts,cfg)
    items = [analyze(p, cfg, stamp) for p in posts if p["url"] not in hidden]
    # Only flag potential duplicates. Exact duplicate URLs are merged in the ledger.
    for i, item in enumerate(items):
        a = item["post"]
        if a["review"].get("duplicate"):
            continue
        for other in items[:i]:
            b = other["post"]
            if b["review"].get("duplicate"):
                continue
            if a["city"] == b["city"] and a["price"] is not None and a["price"] == b["price"] and (
                a["name"] == b["name"] or (a.get("point") and b.get("point") and km(a["point"],b["point"]) < 0.08)
            ):
                item["warn"].append("可能同房 #%s，需核实"%b["id"])
    return sorted(items, key=lambda x: x["sort"])
