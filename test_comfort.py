import unittest
import comfort
import findnear
import ledger
import housing
from test_findnear import post, NOW, CONFIG, LINK

CFG=dict(CONFIG,value_rent=3700)


def photo(*tags):
    return dict(source="图 2",room="窗边",bath="有隔断",kitchen="未见",decision="需问",tags=list(tags))


class Comfort(unittest.TestCase):
    def setUp(self):
        self.db=ledger.connect(":memory:")
        self.addCleanup(self.db.close)

    def add(self,tags,**kwargs):
        url=LINK+str(len(list(ledger.records(self.db))))
        num,_=ledger.save(self.db,post(url=url,**kwargs),NOW)
        ledger.review(self.db,num,dict(visual=photo(*tags),tier="优先"),NOW)
        return num

    def rows(self):
        ps=[dict(p,commute=dict(low=7,high=10,detail="测试",label="电动车")) for p in ledger.records(self.db)]
        return housing.ranked(ps,CFG,NOW)

    def test_price_and_room(self):
        self.add(["卫浴紧"],price=3000)
        self.add(["卧室够用"],price=4000)
        self.add(["卫浴宽松","卧室够用","独厨自述"],price=3700)
        rows=self.rows()
        self.assertEqual([r["post"]["id"] for r in rows],[3,2,1])
        self.assertEqual(rows[-1]["lane"],"备选")
        self.assertIn("3850",comfort.benchmark(rows,CFG))
        self.assertIn("卫生间 有隔断",findnear.render([r["post"] for r in rows],CFG,NOW,True))

    def test_exclusions_and_fees(self):
        self.add(["非对应房间"],price=3200)
        self.add(["同图异价"],price=3200)
        self.add(["独厨自述"],price=3450,floor="1")
        self.add(["明亮"],price=4400)
        ledger.review(self.db,4,{"extra":110},NOW)
        self.add(["卫浴宽松"],price=3900)
        ledger.review(self.db,5,{"extra":40},NOW)
        self.add(["卧室宽松"],price=3650,description="主卧，带厨房")
        self.add(["明亮"],price=3900)
        ledger.review(self.db,7,{"duplicate":5},NOW)
        self.add(["明亮"],price=3700,closed=True)
        self.assertEqual([comfort.monthly(p) for p in comfort.comparables(self.rows(),CFG)],[3940])
        self.assertIn("独卫待核",next(r for r in self.rows() if r["post"]["id"]==1)["warn"])

    def test_review_does_not_refresh_or_restore(self):
        n=self.add(["卧室宽松"])
        with self.assertRaises(ValueError):
            ledger.review(self.db,n,{"visual":photo("卫浴紧","卫浴宽松")})
        old=next(ledger.records(self.db))
        ledger.review(self.db,n,dict(visual=photo("明亮")),"2024-12-19T16:00:00+08:00")
        self.assertEqual(next(ledger.records(self.db))["last_seen"],old["last_seen"])
        ledger.save(self.db,post(url=old["url"],price=3900),NOW)
        self.assertEqual(self.rows()[0]["lane"],"旧线索或有变更")
        self.assertFalse(comfort.comparables(self.rows(),CFG))

    def test_publisher_reply(self):
        import signals
        self.assertEqual(signals.intent("在的宝子"),"可租线索")
        self.assertFalse(signals.intent("还在吗？"))

    def test_visit_without_precise_time(self):
        n=self.add(["深色旧木"])
        ledger.review(self.db,n,dict(status="计划看房",visit_day=NOW[:10],feedback="晚上看房"),NOW)
        row=self.rows()[0]
        self.assertEqual(row["lane"],"看房安排")
        self.assertNotIn("appointment",row["post"]["review"])
        self.assertIn("晚上看房",findnear.render([row["post"]],CFG,NOW,True))
        self.assertEqual(housing.analyze(row["post"],CFG,"2024-12-19T08:00:00+08:00")["status"],"待回访")
        ledger.review(self.db,n,dict(status="已预订",feedback="已有人订"),NOW)
        later=self.rows()[0]
        self.assertEqual(later["lane"],"暂不推进")
        self.assertNotIn("visit_day",later["post"]["review"])
        self.assertFalse(later["post"].get("closed"))

    def test_response_and_kitchen(self):
        n=self.add(["卧室宽松","独厨自述"])
        p=self.rows()[0]["post"]
        p["review"]["kitchen"]="非燃气且与卧室同区"
        self.assertEqual(housing.analyze(p,dict(CFG,prefer_separate_gas=True),NOW)["lane"],"备选")
        for status,lane in (("暂缓","暂缓"),("未回复","旧线索或有变更")):
            ledger.review(self.db,n,dict(status=status,feedback="用户反馈"),NOW)
            row=self.rows()[0]
            self.assertEqual(row["lane"],lane)
            self.assertNotIn("> 你好",findnear.render([row["post"]],CFG,NOW,True))
            self.assertFalse(row["post"].get("closed"))
