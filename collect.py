from urllib.error import HTTPError
import ledger
import sources
import channels
from urllib.parse import urlsplit


def scan(db, cfg, limit, skip=(), blocked=None):
    """List first. Only download a bounded number of likely relevant details."""
    seen, queue = {}, {}
    if blocked is None:
        blocked = set()
    existing = {r["url"]: r for r in ledger.records(db)}
    received = False
    for page in cfg.get("lists", []):
        if ledger.blocked_provider({"url":page},cfg):
            continue
        host = sources.check_page(page)
        if host in blocked:
            continue
        try:
            cards = list(sources.cards(page, sources.fetch(page)))
            if not cards:
                raise ValueError("未解析出卡片")
            received = True
            with db:
                cards = [card for card in cards if not ledger.excluded(db,card,cfg)]
            log = ""
        except (OSError, ValueError) as e:
            cards, log = [], str(e)
            if isinstance(e, HTTPError) and e.code in (403, 429):
                blocked.add(host)
        print(page, len(cards), log, flush=True)
        with db:
            db.execute("INSERT INTO scans VALUES(?,?,?,?)", (ledger.now(), page, len(cards), log))
        for card in cards:
            link = card["url"]
            seen[link] = card
            if link in skip:
                continue
            if cfg.get("ceiling") and card["price"] > cfg["ceiling"]:
                continue
            hit = any(k in card["title"] for k in cfg.get("places", []))
            if cfg.get("require_place") and not hit:
                continue
            old = existing.get(link)
            if old and old["review"].get("status") in ("跳过", "已租"):
                continue
            queue[link] = (not hit, old is not None, "转租" not in card["title"], old["last_seen"] if old else "")
    if not received:
        raise ValueError("未取得任何列表，本轮没有刷新")
    print("列表唯一链接", len(seen), "符合预筛", len(queue), flush=True)
    links = sorted(queue, key=queue.get)[:limit]
    hidden = refresh(db, links, blocked, cfg)
    hidden.update(ledger.hidden_urls(ledger.records(db),cfg))
    return [card for url,card in seen.items() if url not in hidden]


def refresh(db, links, blocked=None, cfg=None):
    cfg = cfg or {}
    hidden = set()
    if blocked is None:
        blocked = set()
    existing = {r["url"]:r for r in ledger.records(db)}
    hidden.update(ledger.hidden_urls(existing.values(),cfg))
    for link in dict.fromkeys(links):
        with db:
            if link in hidden or ledger.excluded(db,{"url":link}, cfg):
                hidden.add(link)
                continue
        if urlsplit(link).hostname in channels.SITES.values():
            print("请在浏览器复核后用 channels 核录", ledger.canonical(link), flush=True)
            continue
        try:
            host = sources.check_page(link)
            if host in blocked:
                raise ValueError("本轮该站受限，未再请求")
            if host == sources.V:
                if link not in existing:
                    raise ValueError("讨论帖先用 import-json 写入城市、名称、月租，再 refresh 核对发布与评论")
                fields = {"city","name","district","price","kind","floor","area","point","term","description","tags","start","end","closed"}
                post = {k:v for k,v in existing[link].items() if k in fields}
                post.update(url=link,**sources.forum_evidence(link,sources.fetch(link),cfg))
            else:
                post = sources.detail(link, sources.fetch(link),cfg)
            with db:
                if ledger.excluded(db, post, cfg):
                    hidden.add(link)
                    continue
            n, action = ledger.save(db, post)
            print(n, action, post["name"], post["price"], post.get("kind", ""), flush=True)
        except (OSError, ValueError, KeyError, TypeError,AttributeError,OverflowError) as err:
            if isinstance(err, HTTPError) and err.code in (403, 429):
                blocked.add(host)
            with db:
                db.execute("UPDATE listings SET checked=?,error=? WHERE url=?", (ledger.now(), str(err), link))
                db.execute("INSERT INTO scans VALUES(?,?,?,?)", (ledger.now(), link, 0, str(err)))
            print(link, "未刷新", err, flush=True)
    return hidden


def check(db, cfg, limit):
    before = {p["url"]:p for p in ledger.records(db)}
    hidden = ledger.hidden_urls(before.values(),cfg)
    focus = [p["url"] for p in before.values()
             if p["review"].get("tier") == "优先"
             and p["url"] not in hidden
             and p["review"].get("status") not in ("已租", "跳过", "已预订", "暂缓")
             and not p["review"].get("duplicate") and not p.get("closed")
             and p["url"].startswith(("https://www.wellcee.com/", "https://www.ehomie.com/","https://www.v2ex.com/t/"))]
    focus.sort(key=lambda url:before[url]["checked"] or "")
    blocked = set()
    hidden = refresh(db, focus[:10], blocked, cfg)
    cards = []
    if cfg.get("lists"):
        try:
            cards = [c for c in scan(db, cfg, limit, set(focus[:10]), blocked) if c["url"] not in hidden]
        except ValueError as exc:
            print("列表异常，保留上次快照", exc)
    changes = []
    after = list(ledger.records(db))
    hidden.update(ledger.hidden_urls(after,cfg))
    for p in after:
        if p["url"] in hidden:
            continue
        old = before.get(p["url"])
        if not old:
            change = "本次新发现"
        elif p["error"] and (p["checked"] != old["checked"] or p["error"]!=old["error"]):
            change = "复查失败"
        elif old.get("signal")!=p.get("signal") or old.get("closed")!=p.get("closed") and p.get("closed"):
            change = "状态更新 · " + (p.get("signal") or "页面关闭")
        elif old["changed"] != p["changed"] or old["price"] != p["price"]:
            change = "标价 %s → %s" % (old["price"],p["price"]) if old["price"] != p["price"] else "原帖有变动"
        elif old.get("last_reply") != p.get("last_reply"):
            change = "作者评论更新"
        elif old["error"] and not p["error"]:
            change = "页面恢复"
        else:
            continue
        changes.append(dict(id=p["id"], name=p["name"], url=p["url"], price=p["price"], change=change,
                            last_reply=p.get("last_reply"),signal=p.get("signal")))
    return cards, changes
