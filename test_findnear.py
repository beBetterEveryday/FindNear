"""Offline regression checks, no accounts, network requests, or live data."""
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import collect
import findnear
import geo
import housing
import ledger
import sources

TEST_PHONE = "138" + "0" * 8
NOW = "2024-12-18T18:00:00+08:00"
TOMORROW = "2024-12-19T18:01:00+08:00"
LINK = "https://www.wellcee.com/cn/rent-apartment/1234"
E_LINK = "https://www.ehomie.com/cn/shanghai/apartment-detail/5678"
CONFIG = dict(city="上海", point=[31.23,121.47], target="公园", ceiling=4500, preferred=4000,
              bath=True, large_bed=True, no_first=True, max_minutes=15, mode="bike",
              earliest="2024-12-25", latest="2025-01-08")


def post(**kwargs):
    return dict(dict(city="上海",name="示例小区",price=4000,url=LINK,description="转租，独卫，双人床",
                     floor="11",point=[31.24,121.47]), **kwargs)


def example_html(link, price=4000):
    obj = dict(url=link, name="示例小区", description="转租。唯一联系方式 " + TEST_PHONE,
               address={"addressLocality":"上海"}, offers={"priceCurrency":"CNY","price":price},
               **{"@type":"RealEstateListing"})
    return '<script type="application/ld+json">'+json.dumps(obj)+'</script>'


class Parser(unittest.TestCase):
    def test_listing(self):
        html = example_html(LINK)+"最后登录 2024-12-17 类型 合租/短租 房间 1卧室/1洗手间 楼层 11 面积 20㎡ 独卫 描述 转租"
        data = sources.detail(LINK,html)
        self.assertEqual((data["floor"],data["term"],data["tags"]), ("11","短租","独卫"))
        self.assertNotIn(TEST_PHONE[:7], data["description"])
        self.assertNotIn("start", data)

    def test_date(self):
        data = sources.detail(E_LINK, example_html(E_LINK)+"租期： 2024/12/26 – 不限")
        self.assertEqual(data["start"], "2024-12-26")
        self.assertFalse(data["end"])

    def test_untrusted_links(self):
        for link in ("http://www.wellcee.com/cn/rent-apartment/1",LINK.replace("www.", "other."),
                     "https://example.org", LINK+"/../2"):
            with self.assertRaises(ValueError):
                sources.check_page(link)
        with self.assertRaises(ValueError):
            sources.detail(LINK,example_html(E_LINK))
        with self.assertRaises(ValueError):
            ledger.canonical("https://example.com/1) [abc](")

    def test_tracking(self):
        self.assertEqual(ledger.canonical(LINK.replace("/cn/", "/en/")+"?from=test"), LINK)
        self.assertEqual(ledger.canonical("https://www.goofish.com/item?id=72&extra=xyz"),
                         "https://www.goofish.com/item?id=72")


class Cases(unittest.TestCase):
    def setUp(self):
        self.db = ledger.connect(":memory:")
        self.addCleanup(self.db.close)
        ledger.save(self.db,post(),NOW)

    def row(self, **fields):
        return dict(next(ledger.records(self.db)), **fields)

    def assess(self, stamp=NOW, **fields):
        return housing.analyze(self.row(**fields), CONFIG, stamp)

    def test_block_brand_and_domain(self):
        cfg=dict(CONFIG,blocked_providers=["示例机构","样本公寓"],blocked_domains=["demo.example.org","agency.example.org"])
        for p in (post(url="https://sh.DEMO.example.org/listing/1"),post(description="详见 https://sh.agency.example.org/detail"),
                  post(review=dict(role="上海示·例 机构经纪")),post(agency="样本公寓")):
            self.assertTrue(ledger.blocked_provider(p,cfg))
        self.assertFalse(ledger.blocked_provider(post(url="https://notdemo.example.org/1"),cfg))
        self.assertFalse(ledger.blocked_provider(post(url="https://demo.example.org.example.net/2"),cfg))
        ledger.review(self.db,1,dict(provider="样本公寓",tier="优先"))
        ledger.save(self.db,post(url=E_LINK),NOW)
        ledger.review(self.db,2,dict(duplicate=1))
        self.assertEqual(housing.ranked(ledger.records(self.db),cfg,NOW),[])
        with patch("sources.fetch") as fetch:
            self.assertEqual(collect.check(self.db,cfg,2),([],[]))
            fetch.assert_not_called()

    def test_blocked_on_card_and_in_details(self):
        cfg=dict(CONFIG,blocked_providers=["样本公寓"],lists=["https://www.wellcee.com/cn/rent-apartment/shanghai/list"])
        cards=[dict(url=LINK,title="样本公寓转租",price=3500),dict(url=LINK+"5",title="个人转租",price=3500)]
        with patch("sources.cards",return_value=cards),patch("sources.fetch",side_effect=[
                "",example_html(LINK+"5").replace('"offers": {','"offers": {"seller":{"name":"样本公寓"},')]) as fetch:
            self.assertEqual(collect.check(self.db,cfg,2),([],[]))
            self.assertEqual(fetch.call_count,2)
        self.assertEqual(len(list(ledger.records(self.db))),1)
        self.assertFalse(housing.ranked(ledger.records(self.db),cfg,NOW))

    def test_first_floor(self):
        for floor in ("1", "1/23", "一层","1楼"):
            self.assertIn("一楼", self.assess(floor=floor)["reason"])
        self.assertFalse(self.assess(floor="11")["reason"])

    def test_bath_and_bed(self):
        for body in ("厨房和卫生间共用","卫生间与室友共用","没有独卫"):
            self.assertTrue(self.assess(description=body)["reason"])
        self.assertIn("独卫待核",self.assess(description="有独用马桶")["warn"])
        self.assertFalse(self.assess(description="非主卧，双人床，独卫")["warn"])
        self.assertIn("双人床待核",self.assess(description="1卧室/1洗手间")["warn"])

    def test_independent_fee_and_role(self):
        item = self.assess(description="中介费0元，多套房源可选")
        self.assertEqual(item["fee"], "原帖称免中介费")
        self.assertNotIn("个人", item["role"])
        self.assertIn("有机构或导流线索，核身份", item["warn"])

    def test_date_and_cash(self):
        for kw in (dict(price=4501),dict(review={"extra":501}),dict(start="2025-01-09"),
                   dict(end="2024-12-24"),dict(closed=True),dict(city="杭州")):
            self.assertEqual(self.assess(**kw)["lane"],"暂不推进")
        self.assertFalse(self.assess(price=4500,start="2025-01-08")["reason"])

    def test_inactivity(self):
        self.assertEqual(self.assess("2024-12-20T18:01:00+08:00")["lane"],"旧线索或有变更")
        self.assertEqual(self.assess(login="2024-12-01")["lane"],"旧线索或有变更")
        ledger.save(self.db,post(), "2024-12-27T18:00:00+08:00")
        self.assertEqual(self.assess("2024-12-27T19:00:00+08:00")["lane"],"旧线索或有变更")

    def test_review(self):
        with self.assertRaises(ValueError):
            ledger.review(self.db,1,dict(status="已确认"),NOW)
        ledger.review(self.db,1,dict(status="已询"),NOW)
        self.assertEqual(self.assess(TOMORROW)["status"],"未回复")
        ledger.review(self.db,1,dict(status="已确认",note="实答"),NOW)
        self.assertEqual(self.assess(TOMORROW)["status"],"需复核")
        self.assertEqual(self.assess()["status"],"已确认")
        ledger.review(self.db,1,dict(status="已约",note="对方确认",appointment=TOMORROW),NOW)
        self.assertEqual(self.assess(TOMORROW)["status"],"待回访")

    def test_changed(self):
        ledger.review(self.db,1,dict(status="已确认",note="回复",question="旧价格"), NOW)
        self.assertEqual(ledger.save(self.db,post(url=LINK+"?src=abc",login="2024-12-18"),NOW),(1,"重见"))
        self.assertEqual(ledger.save(self.db,post(price=3700),NOW),(1,"变更"))
        self.assertEqual(self.assess()["status"],"需复核")
        self.assertNotIn("旧价格",self.assess()["question"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM listings").fetchone()[0],1)

    def test_duplicate(self):
        ledger.save(self.db,post(url=E_LINK),NOW)
        self.assertTrue(any("可能同房" in str(x["warn"]) for x in housing.ranked(ledger.records(self.db),CONFIG,NOW)))
        ledger.review(self.db,2,{"duplicate":1},NOW)
        with self.assertRaises(ValueError):
            ledger.review(self.db,1,{"duplicate":2},NOW)

    def test_route(self):
        path = geo.estimate(dict(seconds=161,metres=636,gaps=[128,58],roads=["路"]), "bike", CONFIG)
        self.assertEqual((path["low"],path["high"]), (7,10))
        self.assertTrue(self.assess(commute=dict(path,low=16,high=19))["reason"])
        self.assertIn("通勤可能超时，先校准出入口", self.assess(commute=dict(path,low=13,high=16))["warn"])
        self.assertEqual(self.assess(review=dict(mode="foot",minutes=5,target="公园",tier="优先"))["lane"],"待查路线")

    def test_route_precedes_price(self):
        slow = self.row(review=dict(mode="bike",minutes=12,route="实测",target="公园"))
        fast = self.row(id=2,price=4300,review=dict(mode="bike",minutes=7,route="实测",target="公园",tier="优先"))
        self.assertEqual(housing.ranked([slow,fast], CONFIG, NOW)[0]["post"]["id"], 2)
        report = findnear.render([slow,fast],CONFIG,NOW,short=True)
        self.assertIn("4300 元", report)
        self.assertNotIn("4000 元", report)

    def test_restricted_host(self):
        with patch("sources.fetch",side_effect=HTTPError(LINK,429,"busy",{},None)) as fetch:
            collect.refresh(self.db,[LINK,LINK+"5"])
            self.assertEqual(fetch.call_count,1)
        self.assertEqual(self.assess()["lane"],"旧线索或有变更")
        self.assertEqual(self.row()["last_seen"],NOW)

    def test_check_delta(self):
        blank_html = example_html(LINK,3900)
        ledger.review(self.db,1,dict(tier="优先"),NOW)
        with patch("sources.fetch",return_value=blank_html):
            _, changes = collect.check(self.db, CONFIG, 3)
            self.assertEqual(changes[0]["change"],"标价 4000 → 3900")
            self.assertFalse(collect.check(self.db, CONFIG, 3)[1])


if __name__ == "__main__":
    unittest.main()
