"""Evidence from listing media, entered by a reviewer. No size inference from pixels."""
from statistics import median

WEIGHTS = {"卧室宽松": 5, "卧室够用": 2, "卧室紧": -8, "卫浴宽松": 6, "卫浴够用": 3,
           "卫浴紧": -8, "深色旧木": -9, "明亮": 2, "大床外观": 1, "有灶头": 2,
           "有阳台": 2, "独厨自述": 4, "同图异价": -14, "报价不清": -9,
           "非对应房间": -10, "信息矛盾": -6, "营销线索": -6, "旧影像": -3}
NO_COMPARISON = {"同图异价","报价不清","非对应房间","信息矛盾","营销线索"}
FIELDS = ("source","room","bath","kitchen","decision")


def validate(v):
    if not isinstance(v,dict) or set(v)!=set(FIELDS)|{"tags"} or any(
            not isinstance(v[k],str) or not v[k].strip() for k in FIELDS):
        raise ValueError("看图请写明来源、卧室、卫浴、厨房和判断，缺少画面请标明未知")
    if not isinstance(v["tags"],list) or not all(isinstance(k,str) and k in WEIGHTS for k in v["tags"]):
        raise ValueError("未知看图标签")
    for group in (("卧室宽松","卧室够用","卧室紧"),("卫浴宽松","卫浴够用","卫浴紧")):
        if len(set(v["tags"]).intersection(group))>1:
            raise ValueError("同一区域的空间判断互相冲突")


def monthly(p):
    return None if p["price"] is None else p["price"] + (p["review"].get("extra") or 0)


def poor_fit(p,cfg):
    rev = p["review"]
    tags = set((rev.get("visual") or {}).get("tags",[]))
    if cfg.get("prefer_separate_gas") and rev.get("kitchen") in ("无厨房","非燃气且与卧室同区"):
        return True
    return bool(tags.intersection(NO_COMPARISON | {"卧室紧","卫浴紧","深色旧木"}))


def grade(p, cfg, minutes, warnings, fee):
    rent = monthly(p)
    v = p["review"].get("visual") or {}
    tags = set(v.get("tags",[]))
    score = sum(WEIGHTS[t] for t in tags)
    if cfg.get("prefer_separate_gas"):
        kitchen = p["review"].get("kitchen")
        if kitchen in ("无厨房","非燃气且与卧室同区"):
            score -= WEIGHTS["独厨自述"] if "独厨自述" in tags else 0
            score -= WEIGHTS["有灶头"] if "有灶头" in tags else 0
            score -= 6
        elif kitchen == "分隔燃气厨房":
            score += 4
    if minutes:
        score -= max(0, minutes-7)
    if rent is not None:
        score -= max(-3, (rent-cfg["value_rent"])/100)
    if "楼层待核" in warnings:
        score -= 2
    if "独卫待核" in warnings:
        score -= 5
    if "双人床待核" in warnings:
        score -= 1 if "大床外观" in tags else 3
    elif cfg.get("large_bed"):
        score += 2
    if "免中介费" in fee:
        score += 1
    if "通勤可能超时，先校准出入口" in warnings:
        score -= 3
    if p["review"].get("recheck") or p.get("error"):
        return -100
    return score


def comparables(rows, cfg):
    """Amounts are asking prices plus disclosed fixed monthly charges only."""
    if not cfg.get("max_minutes") or not cfg.get("bath"):
        return []
    group=[]
    for row in rows:
        p=row["post"]
        v=p["review"].get("visual") or {}
        if (row["lane"] not in ("优先确认","备选","有路线依据") or not v
                or p["review"].get("duplicate") or row["reason"] or monthly(p) is None
                or not p.get("commute") or p["commute"]["high"]>cfg["max_minutes"]
                or "独卫待核" in row["warn"] or "有机构或导流线索，核身份" in row["warn"]
                or NO_COMPARISON.intersection(v["tags"]) or any(k in row["role"] for k in ("机构","营销","经纪"))):
            continue
        group.append(p)
    return sorted(group,key=lambda p:(monthly(p),p["id"]))


def benchmark(rows,cfg):
    group=comparables(rows,cfg)
    if not group:
        return "目前没有满足对比条件的报价。"
    costs=list(map(monthly,group))
    roomy=[monthly(p) for p in group if not {"卧室紧","卫浴紧"}.intersection(p["review"]["visual"]["tags"])]
    screened=(f'去掉明显拥挤的画面后余 {len(roomy)} 条，中位数 {median(roomy):g} 元。仍含画面不足的房间。'
              if roomy and len(roomy)<len(costs) else "")
    return (f'已看图、路线上限不超过 {cfg["max_minutes"]} 分钟且原帖写独卫的 {len(group)} 条，'
            f'已知月支出中位数 {median(costs):g} 元，范围 {min(costs)}–{max(costs)} 元。'
            '已剔除旧帖、重复、报价冲突、营销疑点及不明确对应本间的报价。'
            '含已知固定费，未核实的费用另计。小样本受预算上限影响，只用于本次筛选。'
            +screened+'样本编号按价格排序为 '+ '、'.join(str(p["id"]) for p in group)+'。')


def notes(p):
    v=p["review"].get("visual")
    if not v:
        return []
    lines = ["画面依据　"+v["source"]+" · "+p["review"]["visual_time"][:10],
            "卧室和采光　"+v["room"],"卫生间　"+v["bath"],"厨房和阳台　"+v["kitchen"],
            ("旧图判断待复查　" if p["review"].get("recheck") else "取舍　")+v["decision"]]
    return lines[:-1] if p["review"].get("feedback") else lines
