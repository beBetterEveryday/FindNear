"""Turn public listing statements into minimal, dated evidence. No author handles."""
from datetime import date, datetime, timedelta, timezone
import re

CN = timezone(timedelta(hours=8))


def local_time(value):
    if value in ("", None):
        return ""
    if type(value) in (int,float):
        return datetime.fromtimestamp(value/(1000 if value > 1e11 else 1),CN).isoformat(timespec="seconds")
    value = str(value).strip().replace("/", "-")
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", value):
        return datetime.strptime(value,"%Y-%m-%d").date().isoformat()
    t = datetime.fromisoformat(value.replace("Z","+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=CN)).astimezone(CN).isoformat(timespec="seconds")


def display(value):
    return value[:19].replace("T"," ") if value else "未披露"


def _day(value):
    return date.fromisoformat(value[:10])


# Only a short, self-contained statement about the item counts as closure.
SOLD = re.compile(r"(?:已(?:经)?(?:成功)?(?:转租(?:出去|出|掉|成功|完成)?|转出(?:去)?|转掉|转|租出(?:去)?|出租(?:出去|掉)?|出(?:掉)?|售出|卖掉|卖出|下架|租掉|租)|(?:转租|出租)成功|租出去了|转出去了)(?:了|啦|咯|哈|哦|哟|嘞|完毕)?")
PREFIX = r"^(?:(?:更新|补充|通知|不好意思|抱歉|谢谢大家|感谢关注|刚刚|刚|昨天|今天|这间房子?|这个房子|该房源|房子|房源|本房|这间|这套|状态|目前|现在|我|本人|房间|该房|这套房子?|这套房源|房屋|房|已于\d+月\d+[日号]|谢谢)[：:，,、！! ]*)+"
DURATION = r"(?:半(?:个)?月|半年|(?:\d{1,3}(?:\.\d)?|[一二三四五六七八九十两]{1,3})(?:个)?(?:半)?(?:月|年|天|周)(?:半)?)"
CALENDAR = r"(?:(?:20\d\d[年./-]|今年|明年|后年)?\d{1,2}月(?:\d{1,2}[日号]?|底|初|中旬)?|20\d\d[./-]\d{1,2}[./-]\d{1,2}|\d{1,2}[./-]\d{1,2}(?!\d))"
HINTS = [
    re.compile(r"(?:租期|原合同|合同)[:：]?随时[-—~至到]"+CALENDAR),
    re.compile(r"^到(?:明年|今年|后年)\d{1,2}月(?:\d{1,2}[日号]?)?[。！]?$"),
    re.compile(r"剩余租期[，,]?到\d{2}年\d{1,2}月\d{1,2}[号日]?"),
    re.compile(r"(?:原?合同|原?租期|租约|合约)?(?:到期日|到期时间|截止日|截止时间|结束日期)(?:为|是|[:：])?"+CALENDAR),
    re.compile(r"(?:本月底|下个月底?|年底)(?:原?合同|原?租期)?到期"),
    re.compile(r"(?:原?合同|原?租期|租约|租房合同|合约|续租|短租|转租|可租|签约)(?:目前|可以|还|可)?(?:签|有效|是|截止|结束|到期|时间|为|只|能|[：:])*[至到]了?" + CALENDAR),
    re.compile(CALENDAR + r"(?:左右)?(?:原?合同|原?租期|租约)?(?:到期|截止|结束)"),
    re.compile(r"(?:剩余(?:的)?(?:合同|租期|时间)?|(?:合同|租期|租约|房子)?还(?:剩|有)|还可租|只剩|剩)(?:约|大约|有|为|[:：])?" + DURATION + r"(?:左右)?(?:到期|租期|合同)?"),
    re.compile(r"(?:租期|转租|合同|承租)(?:为|[:：])?"+CALENDAR+r"(?:到|至|[-—–~～])"+CALENDAR),
    re.compile(r"(?:只租|租期(?:为|还有|[:：])?|可短租|诚心出租)" + DURATION),
]


def lease_hint(text):
    flat = re.sub(r"\s+", "", text or "")
    for regex in HINTS:
        for m in regex.finditer(flat):
            if re.match(r"(?:前|后可入住|的?房租|电费|押金|优惠|免租)", flat[m.end():]):
                continue
            return m[0]
    return ""


def intent(text):
    s = re.sub(r"^(?:@[\w.-]+[：:，, ]+)+", "", text.strip()).strip(" \n【】[]。！!，,~～✅🙏")
    s = re.sub(r"^(?:回复|回)\s*@?[\w.-]+[：:]\s*", "", s)
    if s in ("还没租出去","还没转出去","还没有出租","在的宝子","还在的宝子"):
        return "可租线索"
    if re.search(r"[?？]|吗|么|是否|请问|如果|假如|一旦|以为|没有|没[有被]?租|未(?:曾|被)?[出租转]|不是已|[‘“「『]|其他|另一|另有|别的|已出差|室友|有人说",s):
        return ""
    if re.search(r"重新(?:出租|转租|上架|招租)|又(?:空出来|可以租)|恢复出租|还在租|仍可租|还没租出去",s) or s in ("还在","还在的","还在呢","在的","还可以租","还在哦","还没出"):
        return "可租线索"
    s = re.sub(PREFIX,"",re.sub(r"^(?:亲|朋友|您好|你好|谢谢|不好意思)[，,！! ]+","",s))
    if s in ("出租了","租掉啦","转租出去了","已经转租出去了","已转手","已出手"):
        return "已结束"
    s = re.sub(r"^现已","已",s)
    if re.match(r"^(?:这间|这套)?(?:房源|房子)?(?:已被)?(?:预定|预订|已定|已订)(?:了|啦)?$",s):
        return "已预订"
    m = SOLD.match(s)
    if m and re.fullmatch(r"[哈哦呀哟啦～~\s,，!！。；;、]*(?:(?:谢谢|感谢|勿扰|请勿|不用|不再|封贴|不租了|辛苦|大家|别再|停止|无需|不好意思|抱歉).*)?",s[m.end():]):
        return "已结束"
    return ""


def evidence(events, body="", scope="未公开评论"):
    """Discard third-party text. A later generic reply does not undo a closure."""
    dated = []
    for ev in events:
        if ev.get("is_author") is not True:
            continue
        at = local_time(ev.get("time"))
        text = str(ev.get("text",""))
        kind = "补充" if ev.get("kind")=="补充" else "评论"
        state = intent(text)
        hint = lease_hint(text)
        dated.append(dict(at=at,kind=kind,state=state,hint=hint))
    dated.sort(key=lambda x:x["at"])
    replies = [e for e in dated if e["kind"] == "评论"]
    facts = dict(comment_scope=scope)
    if replies:
        facts["last_reply"] = replies[-1]["at"]
        if any(not e["at"] for e in replies):
            facts["comment_scope"] = "有作者回复缺少时间，仅展示可见时间"
    if dated and any(e["kind"]=="补充" for e in dated):
        facts["supplement_at"] = max(e["at"] for e in dated if e["kind"]=="补充")
    if any(e["hint"] for e in dated):
        h = next(e for e in reversed(dated) if e["hint"])
        facts.update(reply_lease=h["hint"],reply_lease_at=h["at"],reply_lease_kind=h["kind"])
    signals = [e for e in dated if e["state"]]
    for line in body.splitlines():
        if (intent(line)=="已结束" or re.match(r"^\s*[【\[]已(?:转租|出租|租出|出掉|出|租)[】\]]",line)
                or re.search(r"[（(【\[]已(?:转租|出租|租出|出掉|出|租)[】\]）)]\s*$",line)):
            signals.insert(0,dict(at="",kind="正文",state="已结束"))
            break
    if signals:
        last = signals[-1]
        prev = [e for e in signals if e["state"]=="已结束"]
        if prev and (last["state"] != "已结束" or any(
                e["state"]=="可租线索" and (not e["at"] or e["at"]==last["at"]) for e in signals)):
            facts.update(signal="状态冲突",signal_at=last["at"],signal_kind=last["kind"])
        else:
            facts.update(signal=last["state"],signal_at=last["at"],signal_kind=last["kind"])
        for e in reversed(signals):
            if e["kind"]=="评论":
                facts["comment_signal"] = e["state"]
                facts["comment_signal_at"] = e["at"]
                break
    return facts


def deadline(hint):
    matches = re.findall(r"(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})",hint)
    if not matches:
        matches = [("20"+y,m,d) for y,m,d in re.findall(r"(?<!\d)(2\d)年(\d{1,2})月(\d{1,2})[日号]",hint)]
    if matches:
        try:
            return date(*map(int,matches[-1])).isoformat()
        except ValueError:
            return ""
    return ""


def lease(p, cfg, today):
    """Only a calendar end may produce a countdown. Never restart relative terms."""
    reply = p.get("reply_lease","")
    body = p.get("body_lease") or lease_hint(p.get("description",""))
    profile = p.get("profile_lease","")
    hint = reply or body or profile
    label = ("发布者"+p.get("reply_lease_kind","评论")+" "+event_time(p,"reply_lease_at")) if reply else ("原文" if body else "简介")
    end = p.get("end") or deadline(hint) or deadline(body)
    parts = []
    if hint:
        parts.append(f"{label}写「{hint}」")
    dates = {value for value in (p.get("end"),deadline(body),deadline(reply)) if value}
    if len(dates)>1:
        parts.append("、".join(sorted(dates))+" 日期冲突，待核")
        end = ""
    elif end:
        days = (_day(end)-today).days
        until = "页面租期至" if p.get("end") else "发布者提及的到期日为"
        parts.append(until + end + ("，已过期" if days<0 else f"，距今天 {days} 天"))
        if days >= 0 and cfg.get("earliest") and cfg.get("latest"):
            first = max(today,_day(cfg["earliest"]),_day(p.get("start") or cfg["earliest"]))
            last = min(_day(cfg["latest"]),_day(end))
            if first<=last:
                lo,hi = (_day(end)-last).days, (_day(end)-first).days
                parts.append("按可入住日期余 " + (str(lo) if lo==hi else f"{lo}–{hi}")+" 天")
    else:
        if not hint and p.get("term"):
            parts.append("原帖租期说明「"+p["term"]+"」" if p.get("channel") else "仅标"+p["term"])
        parts.append("原合同到期日待问")
    return "。".join(parts), end


def event_time(p, field):
    if p.get("last_reply_label") and p.get(field)==p.get("last_reply"):
        return p["last_reply_label"]
    return display(p.get(field))


def timeline(p):
    pub = p.get("published_label") or display(p.get("published"))
    if not p.get("published") and p.get("filter_hit"):
        pub += "，" + p["filter_hit"]
    if p.get("published_source"):
        pub += "（"+p["published_source"]+"）"
    if not p.get("published") and p.get("estimated_created"):
        pub += "，编号推测建帖约 "+p["estimated_created"]
    if p.get("modified") or p.get("modified_label"):
        pub += "，页面修改 " + (p.get("modified_label") or display(p["modified"]))
    if "last_reply" in p:
        reply = p.get("last_reply_label") or (display(p["last_reply"]) if p["last_reply"] else "有作者回复，时间未知")
        if p.get("comment_scope") not in (None,"公开评论"):
            reply += "（"+p["comment_scope"]+"）"
    else:
        reply = p.get("comment_scope") or "未获取评论"
    if p.get("comment_signal"):
        reply += "，" + p["comment_signal"]
        if p.get("comment_signal_at")!=p.get("last_reply"):
            reply += "（"+event_time(p,"comment_signal_at")+"）"
    if p.get("supplement_at"):
        reply += "，作者补充 "+display(p["supplement_at"])
    return pub,reply
