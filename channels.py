"""Browser-assisted searches. Only reviewed listing facts enter the local ledger."""
from datetime import datetime, timedelta
import re
from urllib.parse import quote, urlsplit

import ledger
import signals
import sources

SITES = {"小红书": "www.xiaohongshu.com", "闲鱼": "www.goofish.com"}
STATES = ("已检索", "需本人验证", "需登录", "受限", "读取失败")


def search_url(site, query):
    if site not in SITES or not query.strip() or len(query)>80 or sources.redact(query)!=query:
        raise ValueError("请使用支持的站点和不含联系方式的检索词")
    if site == "小红书":
        # The current desktop search_result_ai UI encodes its keyword twice.
        return "https://www.xiaohongshu.com/search_result_ai?keyword=" + quote(quote(query))
    return "https://www.goofish.com/search?q=" + quote(query)


def queue(db,cfg):
    for site in SITES:
        for query in dict.fromkeys(cfg.get("browser_queries",[])):
            url = search_url(site,query)
            scan = db.execute("SELECT time,found,error FROM scans WHERE source=? ORDER BY time DESC,rowid DESC LIMIT 1",
                              (url,)).fetchone()
            status = "未检索"
            if scan:
                status = signals.display(scan["time"])[:16] + " · " + (scan["error"] or f'核录 {scan["found"]} 帖')
            yield site, query, url, status


def clock(label, stamp):
    """Resolve the UI clock for sorting only. Preserve its granularity for display."""
    now = datetime.fromisoformat(stamp)
    relative = re.fullmatch(r"(\d{1,4})(分钟|小时|天)前",label)
    day = re.fullmatch(r"(昨天|前天|今天)(?: (\d{1,2}):(\d{2}))?",label)
    if relative or label=="刚刚":
        delta = 0 if not relative else int(relative[1])*{"分钟":1,"小时":60,"天":1440}[relative[2]]
        when = (now-timedelta(minutes=delta)).replace(second=0, microsecond=0)
        value = when.date().isoformat() if relative and relative[2]=="天" else when.isoformat()
    elif day:
        when = now - timedelta(days={"今天":0,"昨天":1,"前天":2}[day[1]])
        value = (when.replace(hour=int(day[2]), minute=int(day[3]), second=0, microsecond=0).isoformat()
                 if day[2] else when.date().isoformat())
    elif re.fullmatch(r"\d{1,2}-\d{1,2}",label):
        when = datetime.strptime(f"{now.year}-{label}","%Y-%m-%d").date()
        if when > now.date():
            when = when.replace(year=now.year-1)
        value = when.isoformat()
    else:
        return signals.local_time(label), ""
    return value, label + "（" + signals.display(stamp)[:16] + " 看到）"


def prepare(site, item, cfg, stamp):
    link = ledger.canonical(item["url"])
    if urlsplit(link).hostname != SITES[site]:
        raise ValueError("原帖与检索渠道不符")
    post = dict(channel=site,url=link,city=item.get("city",cfg["city"]),price=item.get("price"))
    for key in ("name","title","district","description","floor","kind","tags","term","scope"):
        if key in item:
            post[key] = sources.redact(str(item[key]))
    for key in ("point","area","start","end","closed"):
        if key in item:
            post[key] = item[key]
    if not post.get("title") or not post.get("name"):
        raise ValueError("请提供原帖标题和房源位置")
    if item.get("active"):
        at, label = clock(item["active"],stamp)
        if at > stamp:
            raise ValueError("账号活动晚于查阅时间")
        post["active_label"] = label or signals.display(at)
        post["login"] = at[:10]
    if "filter_days" in item:
        days = item["filter_days"]
        if site!="闲鱼" or type(days) is not int or days not in (3,7,14):
            raise ValueError("闲鱼新发布筛选须为 3、7 或 14 天")
        post["filter_hit"] = f'{signals.display(stamp)[:16]} 命中闲鱼「新发布·{days}天内」筛选，非精确发布日期'
    for key in ("published","modified"):
        if item.get(key):
            value, label = clock(item[key],stamp)
            post[key] = value
            if label:
                post[key+"_label"] = label
    post["comments"] = []
    latest = ""
    for ev in item.get("comments",[]):
        if ev.get("is_author") is not True:
            continue
        value,label = clock(ev["time"],stamp) if ev.get("time") else ("","")
        post["comments"].append(dict(is_author=True,time=value,text=ev["text"]))
        if value > latest:
            latest = value
            if label:
                post["last_reply_label"] = label
            else:
                post.pop("last_reply_label",None)
    if "scope" not in post:
        post["scope"] = "本轮可见的作者回复" if post["comments"] else "未核实评论区"
    return post


def record(db,cfg,batch):
    site,query = batch["channel"],batch["query"]
    url = search_url(site,query)
    state = batch["state"]
    items = batch.get("items",[])
    if state not in STATES or not isinstance(items,list) or state!="已检索" and items:
        raise ValueError("只可在已检索时记录原帖，验证受限请单独登记")
    stamp = signals.local_time(batch.get("seen") or ledger.now())
    if len(stamp)<19 or stamp>ledger.now():
        raise ValueError("核录时间须为已经发生的日期和时分")
    with db:
        posts = [prepare(site,x,cfg,stamp) for x in items if not ledger.excluded(db,x,cfg)]
        if len({p["url"] for p in posts})!=len(posts):
            raise ValueError("同一批次请合并相同原帖")
        saved = [ledger.save(db,p,stamp,in_batch=True) for p in posts]
        db.execute("INSERT INTO scans VALUES(?,?,?,?)",(stamp,url,len(saved),"" if state=="已检索" else state))
    return saved
