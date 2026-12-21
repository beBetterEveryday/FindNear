"""Build portable boards using only synthetic listings and the bundled itinerary."""
from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import board
import ledger


def rentals():
    stamp = "2025-05-10T12:00:00+08:00"
    cfg = dict(city="示例市", target="中央公园", mode="bike", max_minutes=20,
               bath=True, ceiling=4500, board_title="找房演示 · 模拟数据")
    examples = [
        ("青桐里", 3950, "合租", "6", 9, "个人转租，独卫，带阳台。原合同到 2025 年 11 月 30 日。",
         dict(status="已确认", note="可原价续签，厨房共用。看房时试一下淋浴水压。", extra=0, fee=0)),
        ("白露庭", 3850, "整租", "3", 13, "独立厨卫，朝南，一次性中介费另计。",
         dict(tier="优先", extra=60, fee=960, brief="固定费用已核实，临街卧室需要晚高峰再听一次。")),
        ("云杉小院", 3750, "合租", "5", 17, "南向房间带飘窗，公共厨房。",
         dict(status="已询", note="已询问卫生间是否独用，等回复。")),
        ("小满公馆", 4020, "整租", "8", 12, "独卫，阳台朝东。",
         dict(status="已租", note="发布人已确认租出。")),
    ]
    # An empty directory prevents even a matching local photo manifest from being read.
    with TemporaryDirectory() as tmp, closing(ledger.connect(":memory:")) as db:
        for i, (name, price, kind, floor, minutes, desc, details) in enumerate(examples, 1):
            n, _ = ledger.save(db, dict(url=f"https://example.org/sample/{i}", city=cfg["city"],
                                name=name, price=price, kind=kind, floor=floor, description=desc), stamp)
            ledger.review(db, n, dict(target=cfg["target"], mode=cfg["mode"], minutes=minutes,
                          route="模拟骑行至中央公园", **details), stamp)
        data = board.rental_data(Path(tmp)/"sample-rent", ledger.records(db), cfg, stamp)
    data["hint"] = "点房名看询问稿，试试约看，或在「对比」里切换租期"
    for item in data["items"]:
        item.update(links=[], source="模拟房源", compare=item["id"] in ("1", "2"))
    return data


def build(output):
    blank = dict(kind="rent", case="personal-rent", title="我的找房清单", date="本地记录",
                 hint="先补录房源，再约看和比较", items=[], summary="")
    trip = board.trip_data(board.ROOT/"examples"/"beijing.json")
    return [board.publish(data, output/name) for data, name in (
        (blank, "findnear-blank.html"), (rentals(), "findnear-rent.html"), (trip, "findnear-trip.html"))]


if __name__ == "__main__":
    os.umask(0o077)
    for path in build(board.ROOT/"private"/"examples"):
        print(path)
