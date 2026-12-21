"""Read only public HTML lists and JSON-LD property descriptions. No account access."""
import html
import json
import re
import time
import urllib.parse as url
import urllib.request as http
from datetime import datetime
import signals
import ledger

W = "www.wellcee.com"
E = "www.ehomie.com"
V = "www.v2ex.com"
HOSTS = {W: 1.5, E: 5, V: 2}
last = {}


def check_page(link):
    u = url.urlsplit(link)
    paths = {W:r"/cn/rent-apartment/(\d+|[a-z]+/list)",
             E:r"/cn/[a-z]+/(region-\d+/)?apartment(-detail/\d+|/[a-z0-9-]+)?",
             V:r"/t/\d+"}
    if u.scheme != "https" or u.netloc not in paths or not re.fullmatch(paths[u.netloc], u.path):
        raise ValueError("仅允许受支持的公开租房列表或详情")
    return u.netloc


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(link):
    host = check_page(link)
    time.sleep(max(0, last.get(host, 0) + HOSTS[host] - time.monotonic()))
    last[host] = time.monotonic()
    req = http.Request(link, headers={"User-Agent": "FindNear/0.1 (personal rental shortlist)"})
    with http.build_opener(NoRedirect).open(req, timeout=12) as res:
        if res.headers.get_content_type() != "text/html":
            raise ValueError("网页格式异常")
        raw = res.read(3_000_001)
        if len(raw) > 3_000_000:
            raise ValueError("网页过大")
        return raw.decode("utf-8")


def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", s)).split())


def match(pattern, s, default=""):
    m = re.search(pattern, s, re.S)
    return m[1].strip() if m else default


def cards(link, page):
    """Only return price and public listing information, excluding profile names."""
    host = check_page(link)
    for attrs, body in re.findall(r"<a\b([^>]+)>(.*?)</a>", page, re.S):
        path = match(r'href="(/cn/[^"]+)"', attrs)
        if host == W and re.fullmatch(r"/cn/rent-apartment/\d+", path):
            s = clean(body)
            price = match(r"(\d+)\s*RMB/月", s)
            title = s.split("RMB/月")[-1]
        elif host == E and re.fullmatch(r"/cn/[a-z]+/apartment-detail/\d+", path):
            price = match(r'money="(\d+)"', attrs)
            title = clean(match(r'class="card-title">(.*?)</div>', body))
        else:
            continue
        if price:
            yield dict(url=url.urljoin(link, path), title=redact(title[:210]), price=int(price))


def redact(text):
    text = re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+|(?<!\d)1[3-9]\d{9}(?!\d)", "…", text)
    return re.sub(r"(?i)(微信|微 信|vx|wx|wechat|电话|加v|联系我)[：: ]*[a-z0-9_.=-]{5,}", "…", text)


def _listing(link, page):
    for chunk in re.findall(r"""<script\b[^>]*type=['"]application/ld\+json['"][^>]*>(.*?)</script>""",page,re.I|re.S):
        try:
            data = json.loads(chunk)
        except ValueError:
            continue
        items = data if isinstance(data,list) else data.get("@graph",[data]) if isinstance(data,dict) else []
        for obj in items:
            if not isinstance(obj,dict) or obj.get("@type") not in ("RealEstateListing","Accommodation","DiscussionForumPosting"):
                continue
            u = url.urlsplit(obj.get("url",""))
            if u.path == url.urlsplit(link).path and u.hostname in (None,url.urlsplit(link).hostname):
                return obj
    raise ValueError("无匹配详情，可能撤帖、页面变更或受限")


def _identity(author):
    if not isinstance(author,dict):
        return None
    return author.get("@id") or author.get("url") or author.get("identifier")


def discussion(item, page="", forum=False, cfg=None):
    owner = _identity(item.get("author"))
    events = []
    replies = item.get("comment")
    stack = [replies]
    seen = 0
    while stack:
        c = stack.pop()
        if isinstance(c,list):
            stack.extend(c)
            continue
        if not isinstance(c,dict):
            continue
        seen += 1
        stack.extend([c.get("comment"),c.get("replies")])
        if owner and owner == _identity(c.get("author")):
            events.append(dict(is_author=True,time=c.get("datePublished"),text=clean(c.get("text",""))))
    scope = "公开页未提供评论"
    if replies is not None:
        scope = "公开评论" if events else ("可见评论未识别到作者" if seen else "未见评论")
        if int(item.get("commentCount") or 0)>seen:
            scope = "仅部分评论可见"
    if forum:
        for when,body in re.findall(r'<div class="subtle">\s*<span class="fade">[^<]*<span title="([^"]+)"[^>]*>[^<]*</span></span>.*?<div class="topic_content">(.*?)</div>',page,re.S):
            events.append(dict(is_author=True,kind="补充",text=clean(body),time=when.replace(" +","+")))
    body = item.get("text","") if forum else item.get("description","")
    facts = signals.evidence(events,body or "",scope)
    if cfg:
        # Reuse the verified author replies. Never store a profile or raw replies.
        offer = item.get("offers")
        provider = ledger.blocked_provider(dict(
            title=item.get("headline") or item.get("name"), description=body,
            publisher=item.get("author"), brand=item.get("brand"), comments=events,
            agency=offer.get("seller") if isinstance(offer,dict) else None),cfg)
        if provider:
            facts["provider"] = provider
    if item.get("datePublished") and (forum or item.get("@type")=="Accommodation"):
        facts.update(published=signals.local_time(item["datePublished"]),published_source="原帖发布字段")
    return facts


def _wellcee(link,page,cfg=None):
    # JSON-LD datePosted changes on each GET. Never use it, including as a fallback.
    ident = url.urlsplit(link).path.split("/")[-1]
    facts = {}
    if re.fullmatch(r"1\d{12,15}",ident):
        created = datetime.fromtimestamp(int(ident[:10]),signals.CN)
        if 2015 <= created.year and created <= datetime.now(signals.CN):
            facts["estimated_created"] = created.date().isoformat()
    raw = match(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>',page)
    if not raw:
        return facts
    data = json.loads(raw)
    if not isinstance(data,list):
        return facts
    for obj in data:
        if not isinstance(obj,dict) or "houseStatus" not in obj:
            continue
        def lookup(k):
            pos = obj.get(k)
            return data[pos] if type(pos) is int and 0<=pos<len(data) else None
        if str(lookup("id"))!=ident:
            continue
        when = lookup("createAt")
        if when:
            facts.update(published=signals.local_time(when),published_source="房源创建字段")
        bio = str(lookup("personalDesc") or "")
        provider = ledger.blocked_provider({"description":bio},cfg or {})
        if provider:
            facts["provider"] = provider
        hint = signals.lease_hint(bio)
        if hint:
            facts["profile_lease"] = hint
        if "转租" in bio:
            facts["profile_transfer"] = True
        if signals.intent(bio)=="已结束":
            facts["profile_closed"] = True
        break
    return facts


def forum_evidence(link,page,cfg=None):
    if check_page(link) != V:
        raise ValueError("非支持的讨论帖")
    item = _listing(link,page)
    if item["@type"] != "DiscussionForumPosting":
        raise ValueError("未找到讨论正文")
    facts = discussion(item,page,True,cfg)
    body = item.get("text") or ""
    if signals.lease_hint(body):
        facts["body_lease"] = signals.lease_hint(body)
    if "转租" in body or "转租" in (item.get("headline") or ""):
        facts["profile_transfer"] = True
    return facts


def detail(link, page, cfg=None):
    host = check_page(link)
    item = _listing(link,page)
    offer = item["offers"]
    if offer["priceCurrency"] not in ("RMB", "CNY", "¥", "￥"):
        raise ValueError("币种需人工核对")
    address = item["address"]
    geo = item.get("geo") or {}
    text = clean(re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S|re.I))
    post = dict(url=link, city=address["addressLocality"], district=address.get("addressRegion", ""),
                name=redact(address.get("streetAddress") or item["name"]), price=int(offer["price"]),
                description=redact(item.get("description") or "")[:1800],
                closed=offer.get("availability", "").endswith(("OutOfStock", "SoldOut", "Discontinued")))
    post.update(discussion(item,cfg=cfg))
    if geo.get("latitude") and geo.get("longitude"):
        post["point"] = [float(geo["latitude"]), float(geo["longitude"])]
    if host == W:
        post.update(_wellcee(link,page,cfg))
        post.update(floor=match(r"楼层\s*([^\s]{1,10})\s*面积", text),
                    term=match(r"类型\s*(?:整租|合租)/(\S{1,12})\s*房间", text),
                    rooms=match(r"房间\s*(\d+卧室/\d+洗手间)", text),
                    kind=match(r"类型\s*(整租|合租)/", text),
                    login=match(r"最后登录\s*(\d{4}-\d\d-\d\d)", text),
                    area=match(r"面积\s*(\d+(?:\.\d+)?)", text),
                    deposit=match(r"押金\s*(\d+)\s*RMB", text),
                    tags=redact(match(r"面积\s*\d+(?:\.\d+)?\s*(?:㎡|m²)\s*(.{0,340}?)\s*描述 ", text)))
    else:
        lease = match(r"租期[：:]\s*(\d{4}/\d+/\d+\s*[–—-]\s*(?:\d{4}/\d+/\d+|不限))", text)
        if lease:
            start, end = re.split(r"\s*[–—-]\s*", lease)
            post.update(start=signals.local_time(start), end=signals.local_time(end) if end != "不限" else "")
    return post
