"""Local single-user event store. Every listing can be replayed independently."""
from datetime import datetime, timezone, timedelta
from contextlib import nullcontext
import json
import sqlite3
import re
import unicodedata
import signals
import comfort
from urllib.parse import urlsplit, urlunsplit

CN = timezone(timedelta(hours=8))
FISH_ITEM = "https://www.goofish.com/item?id="
FISH_MOBILE_ITEM = "https://h5.m.goofish.com/item?id="


def now():
    return datetime.now(CN).isoformat(timespec="seconds")


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS listings(
        id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, first_seen TEXT, last_seen TEXT,
        changed TEXT, data TEXT, review TEXT DEFAULT '{}', checked TEXT, error TEXT);
    CREATE TABLE IF NOT EXISTS history(id INTEGER, time TEXT, kind TEXT, data TEXT);
    CREATE TABLE IF NOT EXISTS scans(time TEXT, source TEXT, found INTEGER, error TEXT);
    CREATE TABLE IF NOT EXISTS excluded_urls(url TEXT PRIMARY KEY, provider TEXT NOT NULL);
    """)
    return db


def blocked_provider(post, cfg):
    """Match disclosed providers only. Do not use third-party comments or private identifiers."""
    host = (urlsplit(post.get("url", "")).hostname or "").rstrip(".")
    domains = cfg.get("blocked_domains", ())
    for domain in domains:
        if host == domain or host.endswith("." + domain):
            return domain
    names = cfg.get("blocked_providers", ())
    if not names and not domains:
        return ""
    def compact(value):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value)).casefold())
    fields = ("provider","brand","agency","company","publisher","channel","title","name","tags","description","agent")
    values = [post.get(k,"") for k in fields]
    values.extend((post.get("review") or {}).get(k,"") for k in ("provider","role","feedback","note"))
    values.extend(c.get("text","") for c in post.get("comments") or ()
                  if isinstance(c,dict) and c.get("is_author") is True)
    for value in filter(None, values):
        for domain in domains:
            if re.search(r"(?<![a-z0-9_-])"+re.escape(domain)+r"(?![.a-z0-9_-])", str(value), re.I):
                return domain
        text = compact(value)
        for name in names:
            token = compact(name)
            if token and re.search(r"(?<!非)(?<!不是)(?<!拒绝)(?<!不要)"+re.escape(token)+r"(?!勿扰|别来)", text):
                return name
    return ""


def hidden_urls(posts, cfg):
    """An explicitly linked repost represents the same room, even on another site."""
    posts = list(posts)
    def group(p):
        return p["review"].get("duplicate") or p["id"]
    hidden = {group(p) for p in posts if blocked_provider(p,cfg)}
    return {p["url"] for p in posts if group(p) in hidden}


def excluded(db, post, cfg):
    """Inside the caller's transaction, retain a newly disclosed block on a known URL."""
    if not (cfg.get("blocked_providers") or cfg.get("blocked_domains")):
        return False
    match = blocked_provider(post, cfg)
    link = canonical(post["url"])
    if match:
        db.execute("INSERT OR REPLACE INTO excluded_urls VALUES(?,?)",(link,match))
    else:
        prior = db.execute("SELECT provider FROM excluded_urls WHERE url=?",(link,)).fetchone()
        if prior and blocked_provider(dict(provider=prior[0]),cfg):
            return True
    previous = db.execute("SELECT id,data,review FROM listings WHERE url=?", (link,)).fetchone()
    if previous:
        review = json.loads(previous["review"])
        if blocked_provider(dict(json.loads(previous["data"]),review=review),cfg):
            return True
        if match:
            review["provider"] = match
            db.execute("UPDATE listings SET review=? WHERE id=?", (dump(review),previous["id"]))
    return bool(match)


def canonical(link):
    u = urlsplit(link)
    if u.scheme != "https" or not u.hostname or u.username or u.password or any(c in link for c in "[]()\r\n <>\\"):
        raise ValueError("请提供不带登录信息的 HTTPS 原帖链接")
    if u.hostname in ("xiaohongshu.com","www.xiaohongshu.com"):
        match = re.fullmatch(r"/(?:explore|search_result|discovery/item)/([0-9a-fA-F]{24})/?",u.path)
        if not match:
            raise ValueError("请提供小红书笔记详情页")
        return "https://www.xiaohongshu.com/explore/" + match[1].lower()
    if u.hostname in ("goofish.com","www.goofish.com","h5.m.goofish.com"):
        from urllib.parse import parse_qs
        ids = parse_qs(u.query).get("id", [])
        if u.path != "/item" or len(ids)!=1 or not re.fullmatch(r"[0-9]+",ids[0]):
            raise ValueError("缺少闲鱼商品 ID")
        return FISH_ITEM + ids[0]
    if u.query and not re.search(r"/[a-zA-Z0-9_-]*\d[a-zA-Z0-9_-]*$",u.path):
        raise ValueError("请使用含唯一房源编号的详情链接")
    path = u.path.rstrip("/")
    if not path:
        raise ValueError("请提供详情页")
    if u.hostname == "www.wellcee.com":
        path = re.sub("^/(?:en|tw)/rent-apartment/", "/cn/rent-apartment/", path)
    return urlunsplit(("https", u.hostname, path, "", ""))


def mobile_url(link):
    """Use the app-associated host for display, keeping the stored listing key stable."""
    if link.startswith(FISH_ITEM):
        return FISH_MOBILE_ITEM + canonical(link)[len(FISH_ITEM):]
    return link


def dump(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, allow_nan=False)


def save(db, post, stamp=None, *, evidence_only=False, in_batch=False):
    stamp = stamp or now()
    post = dict(post)
    link = post["url"] = canonical(post["url"])
    if evidence_only:
        if set(post)-{"url","comments","published","published_source","modified"}:
            raise ValueError("补录只接受发布时间、修改时间或评论")
        row = db.execute("SELECT data FROM listings WHERE url=?",(link,)).fetchone()
        if not row:
            raise ValueError("补录前需要已有原帖")
        prior = json.loads(row["data"])
        if "comments" in post:
            for k in ("last_reply","last_reply_label","signal","signal_at","signal_kind","comment_signal","comment_signal_at",
                      "reply_lease","reply_lease_at","reply_lease_kind","supplement_at"):
                prior.pop(k,None)
        post = {**prior,**post}
    if "comments" in post:
        comments = post.pop("comments")
        if not isinstance(comments,list) or not all(isinstance(c,dict) for c in comments):
            raise ValueError("评论须为对象数组，标记 is_author，并给出 time 和 text")
        body = post.get("title","") + "\n" + post.get("description","")
        post.update(signals.evidence(comments,body,post.get("scope") or "导入的可见评论"))
        post.pop("scope",None)
    elif "comment_scope" not in post:
        post.update(signals.evidence([],post.get("description",""),"未获取评论"))
    for field in ("published","modified","last_reply","supplement_at","signal_at","reply_lease_at"):
        if post.get(field):
            post[field] = signals.local_time(post[field])
            if post[field] > signals.local_time(stamp):
                raise ValueError("时间晚于本次采集时间，请核实 "+field)
    pending = post.get("channel") in ("小红书","闲鱼") and post.get("price") is None
    if not post["city"] or not post["name"] or not pending and (type(post["price"]) is not int or post["price"] < 1):
        raise ValueError("城市、房源名及正整数月租必填")
    for key in ("start", "end","login"):
        if post.get(key):
            post[key] = datetime.strptime(post[key], "%Y-%m-%d").date().isoformat()
    if post.get("start") and post.get("end") and post["start"]>post["end"]:
        raise ValueError("起租日晚于结束日")
    if post.get("point"):
        lat, lng = post["point"]
        if not (0 < lat < 60 and 70 < lng < 140):
            raise ValueError("房源坐标范围异常")
    raw = dump(post)
    with nullcontext() if in_batch else db:
        old = db.execute("SELECT * FROM listings WHERE url=?", (link,)).fetchone()
        if not old:
            n = db.execute("INSERT INTO listings(url,first_seen,last_seen,changed,data,checked) VALUES(?,?,?,?,?,?)",
                           (link, stamp, stamp, stamp, raw, stamp)).lastrowid
            action = "新增"
        else:
            n = old["id"]
            prev = json.loads(old["data"])
            if post.get("channel") and not evidence_only and stamp < old["last_seen"]:
                raise ValueError("请勿用更早的渠道快照覆盖当前记录")
            if post.get("channel") and prev.get("published_label") and post.get("published_label"):
                # A changing relative label does not mean the post was republished.
                post["published"] = prev["published"]
                post["published_label"] = prev["published_label"]
            # Incomplete later pages must not silently erase closure evidence.
            for k in ("published","published_source","modified","estimated_created","supplement_at","filter_hit"):
                if prev.get(k) and not post.get(k):
                    post[k] = prev[k]
            if prev.get("last_reply","") > post.get("last_reply",""):
                post.update(last_reply=prev["last_reply"],comment_scope="上次可见，本轮未见相同或更新回复")
                if prev.get("last_reply_label"):
                    post["last_reply_label"] = prev["last_reply_label"]
                else:
                    post.pop("last_reply_label",None)
            for field in ("published","modified"):
                if prev.get(field+"_label") and post.get(field)==prev.get(field):
                    post[field+"_label"] = prev[field+"_label"]
            for k in ("comment_signal","signal","reply_lease"):
                if not prev.get(k):
                    continue
                if not post.get(k) or prev.get(k+"_at","")>post.get(k+"_at","") and post[k]!="已结束":
                    for name in (k,k+"_at",k+"_kind"):
                        if name in prev:
                            post[name] = prev[name]
                elif k=="signal" and prev[k] in ("已结束","状态冲突") and post[k]!="已结束":
                    post[k] = "状态冲突"
            raw = dump(post)
            changed = any(prev.get(k) != post.get(k) for k in
                          ("price", "name", "city", "kind", "title", "description", "start", "end", "deposit", "closed", "point", "floor", "area"))
            changed |= any(k in prev and prev[k] != post.get(k) for k in ("term", "rooms","tags","profile_lease","published"))
            changed |= any(prev.get(k)!=post.get(k) for k in ("body_lease","reply_lease","signal","profile_closed"))
            added = any(prev.get(k)!=post.get(k) for k in
                        ("last_reply","comment_signal","signal_at","comment_signal_at","published","modified",
                         "supplement_at","profile_lease","estimated_created","comment_scope","profile_transfer","filter_hit"))
            action = "变更" if changed else "补充线索" if added else "重见"
            review = json.loads(old["review"])
            if action == "变更":
                review["recheck"] = True
                if prev.get("name") != post.get("name") or prev.get("point") != post.get("point"):
                    for k in ("minutes", "route"):
                        review.pop(k, None)
            db.execute("UPDATE listings SET last_seen=?,changed=?,data=?,review=?,checked=?,error=? WHERE id=?",
                       (old["last_seen"] if evidence_only else stamp,
                        stamp if action == "变更" else old["changed"], raw, dump(review),
                        old["checked"] if evidence_only else stamp, old["error"] if evidence_only else None,n))
        if action != "重见":
            db.execute("INSERT INTO history VALUES(?,?,?,?)", (n, stamp, action, raw))
    return n, action


def review(db, n, patch, stamp=None):
    stamp = stamp or now()
    with db:
        row = db.execute("SELECT review FROM listings WHERE id=?", (n,)).fetchone()
        if not row:
            raise ValueError("未找到编号")
        data = json.loads(row[0])
        allowed = {"status", "note", "minutes", "route", "role", "extra", "duplicate", "recheck", "question", "target", "appointment", "tier", "mode", "fee", "brief"}
        allowed.update(("visual", "feedback", "visit_day", "kitchen"))
        allowed.add("provider")
        if set(patch) - allowed:
            raise ValueError("未知字段 " + str(set(patch) - allowed))
        if "visual" in patch:
            if patch["visual"] is not None:
                comfort.validate(patch["visual"])
            data["visual_time"] = stamp
        if patch.get("tier") not in (None, "优先", "备选"):
            raise ValueError("分组须为优先、备选或 null")
        if "appointment" in patch and patch.get("status")!="已约":
            raise ValueError("看房时间须随已约状态提交")
        if "visit_day" in patch and patch.get("status")!="计划看房":
            raise ValueError("看房日期须随计划看房状态提交")
        if patch.get("kitchen") not in (None,"无厨房","非燃气且与卧室同区","分隔燃气厨房"):
            raise ValueError("未知厨房情况")
        if "feedback" in patch and not isinstance(patch["feedback"], str):
            raise ValueError("跟进反馈须为文字")
        if "status" in patch:
            status = patch["status"]
            if status not in ("待核", "已询", "未回复", "已确认", "已约", "计划看房", "已预订", "暂缓", "已租", "跳过"):
                raise ValueError("未知跟进状态")
            if status == "计划看房":
                day = datetime.strptime(patch.get("visit_day") or "", "%Y-%m-%d").date()
                if day < datetime.fromisoformat(stamp).astimezone(CN).date():
                    raise ValueError("看房日期已过")
                patch = dict(patch,visit_day=day.isoformat())
            else:
                data.pop("visit_day",None)
            if "feedback" not in patch:
                data.pop("feedback",None)
            if status in ("已确认", "已约"):
                if not patch.get("note") or (status == "已约" and not patch.get("appointment")):
                    raise ValueError("需要实际答复摘要，已约还需具体时间")
                if status == "已约":
                    if datetime.fromisoformat(patch["appointment"]).tzinfo is None:
                        raise ValueError("看房时间请带时区")
                    if datetime.fromisoformat(patch["appointment"]) <= datetime.fromisoformat(stamp):
                        raise ValueError("请填写未来的看房时间")
                data["recheck"] = False
            if status != "已约":
                data.pop("appointment",None)
            data["status_time"] = stamp
        data.update(patch)
        if data.get("minutes") is not None and (not data.get("route") or type(data["minutes"]) is not int or data["minutes"] <= 0):
            raise ValueError("通勤分钟数必须附带路线依据")
        if data.get("extra") is not None and (type(data["extra"]) is not int or data["extra"] < 0):
            raise ValueError("固定月费应为非负整数")
        fee = patch.get("fee")
        if fee is not None and not isinstance(fee, str) and (type(fee) not in (int, float) or fee < 0):
            raise ValueError("中介费应为非负金额或说明")
        if data.get("duplicate") is not None:
            ref = db.execute("SELECT review FROM listings WHERE id=?", (data["duplicate"],)).fetchone()
            if n == data["duplicate"] or not ref or json.loads(ref[0]).get("duplicate") or any(
                json.loads(other[0]).get("duplicate")==n for other in db.execute("SELECT review FROM listings")
            ):
                raise ValueError("重复项必须指向独立的其他房源")
        db.execute("UPDATE listings SET review=? WHERE id=?", (dump(data), n))
        db.execute("INSERT INTO history VALUES(?,?,?,?)", (n, stamp, "跟进", dump(patch)))


def records(db):
    for row in db.execute("SELECT * FROM listings ORDER BY id"):
        data = dict(row)
        data.update(json.loads(data.pop("data")))
        data["review"] = json.loads(data["review"])
        yield data
