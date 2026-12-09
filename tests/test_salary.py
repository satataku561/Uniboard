"""
test_salary.py ― 給料計算のテスト（構想書 §4-1 のテストケース）

【実行のしかた】UniBoard フォルダで
    python -m unittest discover tests
  全部通れば最後に "OK"、間違いがあれば "FAILED" と、どのテストが失敗したかが出ます。

【unittest のしくみ（おさらい）】
  - unittest.TestCase を継承したクラスの中の、test_ で始まるメソッドが1つずつ実行される
  - self.assertEqual(実際の値, 期待する値) … 2つが違えばそのテストは失敗
  - setUp() は各テストの前に、tearDown() は各テストの後に毎回呼ばれる

【テストを足すときは】
  計算のルールを変えたり、新しい関数を作ったりしたら、ここに test_◯◯ を足してください。
"""

import os
import sys
import tempfile
import unittest
from datetime import date

# tests フォルダの1つ上（UniBoard フォルダ）を import の検索先に加える。
# これで tests フォルダの中からでも import db などができる。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402   （noqa: 「import がファイルの先頭にない」という警告を出さない印）
import salary  # noqa: E402


def shift(start, end, break_start=None, break_minutes=0, d="2026-12-04"):
    """テスト用のシフト（予定の dict）を手軽に作る。データベースは使わない。"""
    return {"date": d, "start_time": start, "end_time": end,
            "break_start": break_start, "break_minutes": break_minutes}


def job(wage, transport=0, night_rate=0.25):
    """テスト用のバイト先の dict を手軽に作る。"""
    return {"hourly_wage": wage, "night_rate": night_rate, "transport_per_day": transport}


class TestCalcShiftPay(unittest.TestCase):
    """calc_shift_pay()（シフト1回の給料）のテスト。データベースを使わない。"""

    def check(self, wage, ev, normal, night):
        """時給 wage でシフト ev の給料を計算し、通常分・深夜分・合計が期待どおりか確かめる。"""
        pay = salary.calc_shift_pay(ev, job(wage))
        self.assertEqual(pay["normal_pay"], normal)
        self.assertEqual(pay["night_pay"], night)
        self.assertEqual(pay["total"], normal + night)

    def test_normal_only(self):
        # 深夜なし：5時間 × 1,100円 = 5,500円
        self.check(1100, shift("10:00", "15:00"), 5500, 0)

    def test_night(self):
        # 通常 18-22時 4時間 = 4,400円、深夜 22-24時 2時間 × 1,375円 = 2,750円
        self.check(1100, shift("18:00", "24:00"), 4400, 2750)

    def test_night_end_as_0000(self):
        # 終了を "24:00" でなく "00:00" と入れても同じ結果になるか
        self.check(1100, shift("18:00", "00:00"), 4400, 2750)

    def test_cross_day(self):
        # 日またぎ：通常 20-22時 2時間 = 2,400円、深夜 22-翌2時 4時間 × 1,500円 = 6,000円
        self.check(1200, shift("20:00", "02:00"), 2400, 6000)

    def test_break(self):
        # 休憩 20:00-20:30 は通常の時間帯なので、通常が 4.5時間 = 4,950円
        self.check(1100, shift("17:00", "23:00", "20:00", 30), 4950, 1375)

    def test_break_in_night(self):
        # 深夜の時間帯に休憩：深夜 1.5時間 × 1,375円 = 2,062.5円 → 切り捨てて 2,062円
        self.check(1100, shift("18:00", "24:00", "22:30", 30), 4400, 2062)

    def test_early_morning(self):
        # 早朝 4-5時も深夜：深夜 1時間 × 1,250円、通常 5-9時 4時間 × 1,000円
        self.check(1000, shift("04:00", "09:00"), 4000, 1250)

    def test_break_after_midnight(self):
        # 20:00〜翌4:00、休憩 翌1:00から60分 → 通常2h, 深夜5h
        self.check(1000, shift("20:00", "04:00", "01:00", 60), 2000, 6250)

    def test_break_default_middle(self):
        # 10:00〜16:00、休憩60分(開始指定なし) → 真ん中に休憩、通常5h
        pay = salary.calc_shift_pay(shift("10:00", "16:00", None, 60), job(1000))
        self.assertEqual(pay["normal_minutes"], 300)

    def test_transport(self):
        # 交通費は total には入るが、扶養判定用の wage_total には入らない
        pay = salary.calc_shift_pay(shift("10:00", "15:00"), job(1100, transport=400))
        self.assertEqual(pay["wage_total"], 5500)
        self.assertEqual(pay["total"], 5900)


class TestWithDB(unittest.TestCase):
    """データベースを使う関数（月の合計・扶養・実質時給）のテスト。"""

    def setUp(self):
        # 一時フォルダに空のテスト用データベースを作る。
        # 本物の uniboard.db を使うと、テストでデータが消えたり増えたりするため。
        self.tmp = tempfile.TemporaryDirectory()
        db.set_db_path(os.path.join(self.tmp.name, "test.db"))
        db.init_db()
        self.cafe = db.add_job("カフェ", 1100, transport_per_day=200, is_main=True)
        self.izakaya = db.add_job("居酒屋", 1200)

    def tearDown(self):
        self.tmp.cleanup()   # テストが終わったら一時フォルダごと消す

    def test_monthly_pay(self):
        db.add_event("job", "カフェ", "2026-12-01", "10:00", "15:00", job_id=self.cafe)
        db.add_event("job", "居酒屋", "2026-12-04", "18:00", "24:00", job_id=self.izakaya)
        db.add_event("job", "カフェ", "2027-01-01", "10:00", "15:00", job_id=self.cafe)
        # 5500+200 + 4800+3000
        self.assertEqual(salary.monthly_pay(2026, 12), 13500)

    def test_fuyo_excludes_transport(self):
        db.add_event("job", "カフェ", "2026-12-01", "10:00", "15:00", job_id=self.cafe)
        status = salary.fuyo_status(2026)
        self.assertEqual(status["earned"], 5500)
        self.assertEqual(status["remaining"], 1230000 - 5500)

    def test_effective_hourly_wage(self):
        db.add_event("job", "居酒屋", "2026-11-20", "18:00", "24:00", job_id=self.izakaya)
        # (4800+3000) / 6h = 1300
        self.assertAlmostEqual(salary.effective_hourly_wage(date(2026, 12, 2)), 1300)

    def test_effective_hourly_wage_fallback(self):
        self.assertEqual(salary.effective_hourly_wage(date(2026, 12, 2)), 1100)

    def test_to_work_minutes(self):
        self.assertEqual(salary.to_work_minutes(770, 1100), 42)


if __name__ == "__main__":
    unittest.main()
