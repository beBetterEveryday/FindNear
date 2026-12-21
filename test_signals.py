"""Synthetic, offline regressions for time, identity, and availability."""
import json
import unittest
from datetime import date
from unittest.mock import patch

import collect
import findnear
import housing
import ledger
import signals
import sources
from test_findnear import TEST_PHONE, NOW, TOMORROW, LINK, E_LINK, CONFIG, example_html, post

THREAD = "https://www.v2ex.com/t/55"
TODAY = date(2024,12,18)


def comment(at, text, owner=True):
    return dict(time=at, text=text, is_author=owner)


def thread(replies):
    obj = {"@type":"DiscussionForumPosting", "url":THREAD, "author":{"url":"author1"},
           "datePublished":"2024-12-01T23:01:02Z", "comment":replies}
    return '<script type="application/ld+json">'+json.dumps(obj)+'</script>'


class Evidence(unittest.TestCase):
    def test_lease_exact_range(self):
        desc = "租期2024-12-26至2025-06-03"
        label,end = signals.lease(post(start="2024-12-26", description=desc),CONFIG,TODAY)
        self.assertEqual(end,"2025-06-03")
        self.assertIn("146–159 天",label)
        self.assertIn("167 天",label)

    def test_duration_without_end(self):
        for text,term in [("剩余租期 3 个月","3个月"),("房子还有半年到期","半年"),
                          ("租期还剩2个半月","2个半月"),("原合同签至6月16日","6月16日"),
                          ("合同到明年5月底","明年5月底")]:
            label,end = signals.lease(post(description=text), CONFIG, TODAY)
            self.assertIn(term,label)
            self.assertFalse(end)
        for text in ("两个月电费100元","个人已住三个月","租期不限","可以续租一年","还有半年房租"):
            self.assertFalse(signals.lease_hint(text))

    def test_conflicting_end(self):
        label,end = signals.lease(post(description="合同到2025年5月1号", end="2025-06-01"),CONFIG,TODAY)
        self.assertFalse(end)
        self.assertIn("冲突",label)

    def test_author_statement(self):
        for text in ("已出","已出掉","已转租","转出去了","已经租出去了","房子已出租，谢谢","已转租了哈","@abc 已租出","已下架"):
            self.assertEqual(signals.intent(text),"已结束",text)
        for text in ("已租了吗","是否已转租","还没租出去","我已经租了三年","已出差","床已出掉","已租到别的房子",
                     "如果已转租我会删帖","我以为已经租了","隔壁已租","主卧已转租，次卧还在","已转租给你了吗？"):
            self.assertNotEqual(signals.intent(text),"已结束",text)

    def test_latest_vs_state(self):
        events = [comment("2024-12-17T23:45:00Z","谢谢"),comment("2024-12-15","已出掉"),
                  comment("2024-12-18T00:45:00Z","在吗",False)]
        facts=signals.evidence(events)
        self.assertEqual(facts["signal"],"已结束")
        self.assertEqual(facts["last_reply"],"2024-12-18T07:45:00+08:00")
        self.assertEqual(facts["comment_signal_at"],"2024-12-15")

    def test_conflict(self):
        events=[comment("2024-12-12","已转租"),comment("2024-12-16","重新出租")]
        self.assertEqual(signals.evidence(events)["signal"],"状态冲突")

    def test_forum_identity_and_supplement(self):
        other={"text":"已出掉","author":{"url":"author2","name":"same"},"datePublished":"2024-12-16"}
        reply={"text":"原合同到2025年8月1日","author":{"url":"author1"},"datePublished":"2024-12-14"}
        page=thread([other,{"comment":[reply]}])
        facts=sources.forum_evidence(THREAD,page)
        self.assertNotIn("signal",facts)
        self.assertEqual(facts["last_reply"],"2024-12-14")
        self.assertEqual(facts["published"],"2024-12-02T07:01:02+08:00")
        self.assertIn("2025年8月1日",facts["reply_lease"])
        page+='<div class="subtle"><span class="fade">Supplement <span title="2024-12-17 13:03:45 +08:00">test</span></span><div class="topic_content"><p>已租出</p></div></div>'
        data=sources.forum_evidence(THREAD,page)
        self.assertEqual(data["signal_kind"],"补充")
        self.assertEqual(data["last_reply"],"2024-12-14")
        self.assertNotIn("author1",ledger.dump(data))

    def test_ignore_unknown_author(self):
        raw=thread([{"text":"已转租","author":{"name":"author1"},"datePublished":"2024-12-11"}])
        facts=sources.forum_evidence(THREAD,raw)
        self.assertNotIn("last_reply",facts)
        self.assertNotIn("signal",facts)

    def test_wellcee_generated_post_date(self):
        ident = "1734220800" + "0" * 6  # 2024-12-15 UTC, synthetic suffix
        url=LINK.replace("1234",ident)
        nuxt=[{"houseStatus":3,"createAt":4,"id":1,"personalDesc":2},ident,"剩余租期4个月",2,None]
        for stamp in (NOW,TOMORROW):
            html=example_html(url).replace('"address":', '"datePosted":"'+stamp+'","address":')
            html+='<script id="__NUXT_DATA__">'+json.dumps(nuxt)+'</script>'
            data=sources.detail(url,html)
            self.assertNotIn("published",data)
            self.assertEqual(data["estimated_created"],"2024-12-15")
            self.assertEqual(data["profile_lease"],"剩余租期4个月")

    def test_zero_padding(self):
        data=sources.detail(E_LINK,example_html(E_LINK)+"租期：2025/1/1 – 2025/6/3")
        self.assertEqual(data["start"],"2025-01-01")
        self.assertEqual(data["end"],"2025-06-03")


class Integration(unittest.TestCase):
    def setUp(self):
        self.db=ledger.connect(":memory:")
        self.addCleanup(self.db.close)

    def assess(self):
        return housing.analyze(next(ledger.records(self.db)),CONFIG,NOW)

    def test_old_post_isnt_republished_by_login(self):
        ledger.save(self.db,post(estimated_created="2024-08-08",login="2024-12-18"),NOW)
        self.assertEqual(self.assess()["lane"],"旧线索或有变更")
        self.assertIn("推测",self.assess()["published"])

    def test_closure_survives_incomplete_refresh(self):
        ledger.save(self.db,post(comments=[comment("2024-12-17","已转租")]),NOW)
        ledger.save(self.db,post(),NOW)
        self.assertEqual(self.assess()["lane"],"暂不推进")
        self.assertIn("上次可见",self.assess()["last_reply"])
        ledger.save(self.db,post(comments=[comment("2024-12-18","重新上架")]),NOW)
        self.assertEqual(self.assess()["lane"],"旧线索或有变更")

    def test_supplement_does_not_claim_page_refresh(self):
        ledger.save(self.db,post(),NOW)
        self.db.execute("UPDATE listings SET error='old error'")
        ledger.save(self.db,dict(url=LINK,comments=[comment("2024-12-17","已转租")]),
                    TOMORROW,evidence_only=True)
        p = self.assess()["post"]
        self.assertEqual(p["last_seen"],NOW)
        self.assertEqual(p["error"],"old error")
        self.assertEqual(p["description"],post()["description"])
        self.assertEqual(p["signal"],"已结束")

    def test_comment_cannot_erase_dated_lease(self):
        p = post(description="租期至2025年5月1日",reply_lease="还剩四个月")
        self.assertEqual(signals.lease(p,CONFIG,TODAY)[1],"2025-05-01")
        p["reply_lease"]="合同到2025年6月3号"
        self.assertFalse(signals.lease(p,CONFIG,TODAY)[1])

    def test_role_privacy(self):
        ledger.save(self.db,post(comments=[comment("2024-12-18",TEST_PHONE + " 已租",False),
                                          comment("2024-12-17","还有半年，联系 " + TEST_PHONE)]),NOW)
        self.assertNotIn(TEST_PHONE,ledger.dump(self.assess()))
        self.assertNotIn(TEST_PHONE,self.db.execute("SELECT data FROM history").fetchone()[0])

    def test_forum_refresh_and_delta(self):
        ledger.save(self.db,post(url=THREAD),NOW)
        ledger.review(self.db,1,dict(tier="优先"),NOW)
        raw=thread([{"author":{"url":"author1"},"text":"已转租","datePublished":"2024-12-17"}])
        with patch("sources.fetch",return_value=raw),patch("ledger.now",return_value=NOW):
            changes=collect.check(self.db,CONFIG,0)[1]
            self.assertIn("已结束",changes[0]["change"])
            self.assertEqual(self.assess()["lane"],"暂不推进")
            self.assertFalse(collect.check(self.db,CONFIG,0)[1])

    def test_reject_bad_time(self):
        with self.assertRaises(ValueError):
            ledger.save(self.db,post(published=TOMORROW),NOW)
        with self.assertRaises(ValueError):
            ledger.save(self.db,post(start="2025-01-09",end="2024-09-05"),NOW)

    def test_appt(self):
        ledger.save(self.db,post(),NOW)
        with self.assertRaises(ValueError):
            ledger.review(self.db,1,dict(appointment="昨天"),NOW)
        ledger.review(self.db,1,dict(status="已约",appointment=TOMORROW,note="确认"),NOW)
        ledger.review(self.db,1,dict(status="待核"),NOW)
        self.assertNotIn("appointment",self.assess()["post"]["review"])

    def test_shortlist_excludes_closed(self):
        ledger.save(self.db,post(url=THREAD,comments=[comment("2024-12-17","已出掉")]),NOW)
        ledger.review(self.db,1,dict(tier="优先",minutes=8,target=CONFIG["target"],mode="bike",route="实测"),NOW)
        self.assertNotIn(THREAD,findnear.render(ledger.records(self.db),CONFIG,NOW,short=True))
        self.assertIn("发布者称已结束",findnear.render(ledger.records(self.db),CONFIG,NOW))
