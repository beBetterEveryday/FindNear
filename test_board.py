"""Offline checks for the portable board, using only synthetic data."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

import board
import findnear
import ledger

STAMP = "2024-12-20T14:15:00+08:00"


class BoardTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)/"sample"
        self.db=ledger.connect(":memory:")
        self.addCleanup(self.db.close)
        self.cfg={"city":"上海","blocked_providers":["示例经纪"]}
        for n in range(1,4):
            ledger.save(self.db,dict(city="上海",name="测试"+str(n),price=3800,
                  description="示例经纪" if n==3 else "</script><img src=x>",
                  url="https://www.goofish.com/item?id="+str(n)),STAMP)
        ledger.review(self.db,2,dict(duplicate=1),STAMP)

    def data(self):
        return board.rental_data(self.base,ledger.records(self.db),self.cfg,STAMP)

    def test_source_links_filtered_grouped_and_escaped(self):
        output=board.publish(self.data(),self.base.with_suffix(".html")).read_text()
        self.assertNotIn("</script><img src=x>",output)
        payload=json.loads(re.search(r'id="data">(.*?)</script>',output,re.S)[1])
        self.assertEqual(len(payload["items"]),1)
        self.assertEqual(len(payload["items"][0]["links"]),2)
        self.assertIn("h5.m.goofish.com",payload["items"][0]["links"][0]["url"])
        self.assertNotIn("示例经纪",str(payload["items"]))

    def test_time_zone_and_past_visit(self):
        ledger.review(self.db,1,dict(status="已约",appointment="2024-12-20T12:00:00+00:00",note="入口见"),STAMP)
        self.assertEqual(self.data()["items"][0]["at"],"2024-12-20T20:00")
        ledger.review(self.db,1,dict(status="计划看房",visit_day="2024-12-20"),STAMP)
        later=board.rental_data(self.base,ledger.records(self.db),self.cfg,"2024-12-21T10:00:00+08:00")
        self.assertEqual(later["items"][0]["status"],"计划看房")

    def test_separate_decision(self):
        self.cfg["decision"]=dict(name="线下带看",price=4200,fee=800)
        self.assertEqual(self.data()["selected"]["fee"],800)
        self.assertEqual(self.data()["items"][0]["price"],3800)
        report=findnear.render(ledger.records(self.db),self.cfg,STAMP,short=True)
        self.assertIn("一次性中介费 800",report)
        self.assertNotIn("你好",report)

    def test_photos_scoped_by_project(self):
        with self.assertRaises(ValueError):
            board.photo(self.base.parent,"../outside.jpg")
        with self.assertRaises(ValueError):
            board.photo(self.base.parent,"sample.db")
        self.assertFalse(self.data()["items"][0]["photos"])
