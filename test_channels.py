"""Offline checks for searches performed in the signed-in browser."""
from unittest import TestCase
from unittest.mock import patch
import channels
import collect
import findnear
import geo
import housing
import ledger
import signals

NOW = "2024-12-19T12:30:00+08:00"
BOOK = "https://www.xiaohongshu.com/explore/"+"a1"*12
FISH = "https://www.goofish.com/item?id=23456"
FISH_MOBILE = "https://h5.m.goofish.com/item?id=23456"
CFG = dict(city="上海",target="办公楼",max_minutes=15,commute_margin=2,mode="ebike",
           browser_queries=["小区 转租"],bath=True,ceiling=4500,
           earliest="2024-12-25",latest="2025-01-08")


def item(url=BOOK,**kwargs):
    return dict(dict(url=url,title="个人转租",name="示例小区"),**kwargs)


def run(*items,site="小红书",state="已检索",stamp=NOW):
    return dict(channel=site,query=CFG["browser_queries"][0],state=state,seen=stamp,items=list(items))


class Browser(TestCase):
    def setUp(self):
        self.db=ledger.connect(":memory:")
        self.addCleanup(self.db.close)
        mock=patch("ledger.now",return_value="2024-12-20T15:00:00+08:00")
        mock.start()
        self.addCleanup(mock.stop)

    def row(self):
        return next(ledger.records(self.db))

    def test_queue_not_a_scan(self):
        self.assertEqual([e[3] for e in channels.queue(self.db,CFG)],["未检索","未检索"])
        channels.record(self.db,CFG,run(site="闲鱼",state="需本人验证"))
        self.assertIn("需本人验证",list(channels.queue(self.db,CFG))[1][-1])
        self.assertFalse(list(ledger.records(self.db)))
        self.assertIn("keyword=%25",channels.search_url("小红书","转租"))
        self.assertIn("/search?q=%",channels.search_url("闲鱼","转租"))

    def test_provider_filter_on_disclosure_and_import(self):
        cfg=dict(CFG,blocked_providers=["示例机构","样本公寓","demo"])
        channels.record(self.db,cfg,run(item(price=3400)))
        blocked=item(price=3400,comments=[dict(text="由样本公寓签约",is_author=True)])
        self.assertFalse(channels.record(self.db,cfg,run(blocked)))
        self.assertFalse(channels.record(self.db,cfg,run(item(price=3400))))
        self.assertFalse(channels.record(self.db,cfg,run(item(FISH,price=3500,provider="ＤＥＭＯ"),site="闲鱼")))
        self.assertFalse(channels.record(self.db,cfg,run(item(FISH_MOBILE,price=3500),site="闲鱼")))
        rows=list(ledger.records(self.db))
        self.assertEqual(len(rows),1)
        self.assertNotIn(BOOK,findnear.browser_report(self.db,rows,cfg,NOW))
        self.assertNotIn(BOOK,findnear.render(rows,cfg,NOW))
        self.assertIn(BOOK,findnear.render(rows,CFG,NOW))
        self.assertIn("核录 0 帖",next(channels.queue(self.db,cfg))[-1])

    def test_do_not_block_negation_or_other_users(self):
        cfg=dict(CFG,blocked_providers=["示例机构","样本公寓"])
        p=item(price=3650,description="不是示例机构，样本公寓勿扰",comments=[dict(text="样本公寓吗",is_author=False)])
        self.assertTrue(channels.record(self.db,cfg,run(p)))

    def test_clean_and_merge(self):
        link=BOOK.replace("explore","search_result")+"?xsec_token=dummy"
        channels.record(self.db,CFG,run(item(link,price=3200,published="13分钟前")))
        channels.record(self.db,CFG,run(item(BOOK,price=3200,published="1小时前"),stamp="2024-12-19T13:35:00+08:00"))
        self.assertEqual(len(list(ledger.records(self.db))),1)
        self.assertNotIn("dummy","".join(self.db.iterdump()))
        self.assertEqual(self.row()["url"],BOOK)
        self.assertIn("13分钟前",signals.timeline(self.row())[0])
        self.assertNotIn("recheck", self.row()["review"])

    def test_fee_unknown_price_and_author_lease(self):
        comments=[dict(text="到明年5月",time="57分钟前",is_author=True),
                  dict(text="已转租",time="刚刚",is_author=False)]
        channels.record(self.db,CFG,run(item(modified="1小时前",comments=comments)))
        p=self.row()
        self.assertNotIn("published",p)
        self.assertEqual(p["reply_lease"],"到明年5月")
        r=housing.analyze(p,CFG,NOW)
        self.assertEqual(r["lane"],"待询价")
        self.assertIn("57分钟前",r["last_reply"])
        self.assertNotIn("None",findnear.browser_report(self.db,[p],CFG,NOW))
        self.assertIn("月租多少",r["question"])
        self.assertNotIn("已转租","".join(self.db.iterdump()))

    def test_pinned_author_closure_survives_revisit(self):
        replies=[dict(text="已出租",is_author=True,time="1天前"),
                 dict(text="谢谢",is_author=True,time="5分钟前")]
        channels.record(self.db,CFG,run(item(comments=replies,published="6天前")))
        self.assertEqual(self.row()["signal"],"已结束")
        self.assertIn("5分钟前",signals.timeline(self.row())[1])
        channels.record(self.db,CFG,run(item(),stamp="2024-12-19T16:00:00+08:00"))
        self.assertEqual(housing.analyze(self.row(),CFG,NOW)["lane"],"暂不推进")

    def test_goofish_canonical_and_refresh(self):
        channels.record(self.db,CFG,run(item(FISH+"&ref=tracking",price=3550,title="转租（已转租）"),site="闲鱼"))
        self.assertEqual(self.row()["url"],FISH)
        self.assertEqual(self.row()["signal"],"已结束")
        with patch("sources.fetch") as fetch:
            collect.refresh(self.db,[FISH])
            fetch.assert_not_called()
        self.assertIsNone(self.row()["error"])

    def test_goofish_mobile_round_trip(self):
        for url in (FISH, FISH_MOBILE + "&ref=tracking"):
            channels.record(self.db,CFG,run(item(url,price=4000),site="闲鱼"))
        rows=list(ledger.records(self.db))
        self.assertEqual([p["url"] for p in rows],[FISH])
        self.assertEqual(ledger.mobile_url(BOOK),BOOK)
        self.assertEqual(ledger.mobile_url(FISH),FISH_MOBILE)
        for doc in (findnear.render(rows,CFG,NOW),findnear.browser_report(self.db,rows,CFG,NOW)):
            self.assertIn(FISH_MOBILE,doc)
            self.assertNotIn(FISH,doc)
        with self.assertRaises(ValueError):
            ledger.canonical(FISH_MOBILE+"&id=2")

    def test_goofish_activity_not_publication_or_comment(self):
        channels.record(self.db,CFG,run(item(FISH,price=4000,filter_days=3,active="2小时前"),site="闲鱼"))
        p=self.row()
        self.assertNotIn("published",p)
        self.assertNotIn("last_reply",p)
        self.assertEqual(p["login"],"2024-12-19")
        self.assertIn("新发布·3天内",signals.timeline(p)[0])
        self.assertIn("账号活跃　2小时前",findnear.browser_report(self.db,[p],CFG,NOW))
        channels.record(self.db,CFG,run(item(FISH,price=4000),site="闲鱼",stamp="2024-12-20T13:00:00+08:00"))
        self.assertIn("2024-12-19",self.row()["filter_hit"])
        self.assertNotIn("2024-12-20",self.row()["filter_hit"])
        with self.assertRaises(ValueError):
            channels.record(self.db,CFG,run(item(FISH,filter_days=1),site="闲鱼"))

    def test_cross_source_link_is_visible_on_primary(self):
        channels.record(self.db,CFG,run(item(price=4200)))
        channels.record(self.db,CFG,run(item(FISH,price=4200),site="闲鱼"))
        ledger.review(self.db,2,dict(duplicate=1),NOW)
        doc=findnear.browser_report(self.db,list(ledger.records(self.db)),CFG,NOW)
        self.assertIn("同房线索　[闲鱼",doc.split("## 暂不推进")[0])
        self.assertIn(FISH_MOBILE,doc.split("## 暂不推进")[0])

    def test_reject_wrong_host_and_rollback(self):
        for batch in (run(item(FISH)),run(item("https://www.goofish.com/item?id=2&id=3"),site="闲鱼"),
                      run(item(),state="受限"),run(item(BOOK),item(BOOK[:-1]+"b",price=-1))):
            with self.assertRaises(ValueError):
                channels.record(self.db,CFG,batch)
        self.assertFalse(list(ledger.records(self.db)))
        self.assertEqual(self.db.execute("SELECT count(*) FROM scans").fetchone()[0],0)

    def test_dates_and_lease(self):
        self.assertEqual(channels.clock("昨天 23:40",NOW)[0],"2024-12-18T23:40:00+08:00")
        self.assertEqual(channels.clock("12-28","2025-01-01T12:00:00+08:00")[0],"2024-12-28")
        self.assertEqual(signals.deadline(signals.lease_hint("剩余租期，到25年7月19号")),"2025-07-19")
        channels.record(self.db,CFG,run(item(description="租期：随时-2025.7.22",price=4300)))
        self.assertIn("195–209",housing.analyze(self.row(),CFG,NOW)["lease"])

    def test_route_margin_does_not_override_exclusions(self):
        c=geo.estimate(dict(seconds=732,metres=3077,gaps=[88,58],roads=["示例路"]),"ebike",CFG)
        self.assertEqual((c["low"],c["high"]),(14,17))
        self.assertIn("自行车含预留约 16–19",c["detail"])
        channels.record(self.db,CFG,run(item(price=4000)))
        p=dict(self.row(),commute=dict(c,low=16,high=19),review=dict(tier="优先"))
        self.assertEqual(housing.analyze(p,CFG,NOW)["lane"],"扩围待实测")
        for body in ("合租公共厕所","卫生间公用"):
            self.assertEqual(housing.analyze(dict(p,description=body),CFG,NOW)["lane"],"暂不推进")
        p["commute"]["low"]=18
        self.assertEqual(housing.analyze(p,CFG,NOW)["lane"],"暂不推进")
