"""
test_schedule_attendance.py ― 授業の毎週表示・重なり判定・出欠の計算・固定費のテスト

【実行のしかた】UniBoard フォルダで
    python -m unittest discover tests

unittest の基本は test_salary.py の先頭の説明を見てください。
"""

import os
import sys
import tempfile
import unittest
from datetime import date

# tests フォルダの1つ上（UniBoard フォルダ）を import の検索先に加える
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import attendance  # noqa: E402
import db  # noqa: E402
import schedule  # noqa: E402


class Base(unittest.TestCase):
    """下のテストクラスで共通の準備。継承すると setUp / tearDown が引き継がれる。

    毎回、空のテスト用データベースに次の2つの授業を入れた状態から始まる。
      統計学：後期・月曜・3限（13:00〜14:30）・欠席上限5回
      英語  ：後期・水曜・1限（9:00〜10:30）・欠席上限4回
    """

    def setUp(self):
        # 本物の uniboard.db を汚さないよう、一時フォルダにテスト用データベースを作る
        self.tmp = tempfile.TemporaryDirectory()
        db.set_db_path(os.path.join(self.tmp.name, "test.db"))
        db.init_db()
        # 後期: 2026-09-24 〜 2027-01-31（初期設定）
        self.stats = db.add_course("統計学", 2, 0, 3, room="B305")   # 月3限
        self.eng = db.add_course("英語", 2, 2, 1, absence_limit=4)   # 水1限

    def tearDown(self):
        self.tmp.cleanup()


class TestSchedule(Base):
    def test_weekly(self):
        # 2026-11-30(月) 〜 12-06(日)
        items = schedule.expand_classes(date(2026, 11, 30), date(2026, 12, 6))
        self.assertEqual([(i["name"], i["date"], i["start_time"]) for i in items],
                         [("統計学", "2026-11-30", "13:00"), ("英語", "2026-12-02", "09:00")])

    def test_outside_semester(self):
        self.assertEqual(schedule.expand_classes(date(2026, 8, 3), date(2026, 8, 9)), [])

    def test_cancel_and_makeup(self):
        db.add_course_change(self.stats, "2026-11-30", "cancel")
        db.add_course_change(self.stats, "2026-12-05", "makeup", period_no=2)
        items = schedule.expand_classes(date(2026, 11, 30), date(2026, 12, 6))
        stats = [i for i in items if i["name"] == "統計学"]
        self.assertTrue(stats[0]["cancelled"])
        self.assertEqual((stats[1]["date"], stats[1]["start_time"], stats[1]["makeup"]),
                         ("2026-12-05", "10:40", True))

    def test_overlap(self):
        ev = {"date": "2026-11-30", "start_time": "12:00", "end_time": "14:00"}
        self.assertEqual([c["name"] for c in schedule.find_overlaps(ev)], ["統計学"])

    def test_no_overlap_touching(self):
        ev = {"date": "2026-11-30", "start_time": "14:30", "end_time": "18:00"}
        self.assertEqual(schedule.find_overlaps(ev), [])

    def test_overlap_next_day(self):
        # 火曜 22:00〜翌10:00 は水曜1限と重なる
        ev = {"date": "2026-12-01", "start_time": "22:00", "end_time": "10:00"}
        self.assertEqual([c["name"] for c in schedule.find_overlaps(ev)], ["英語"])


class TestAttendance(Base):
    def test_effective_absences(self):
        for d in ["2026-10-05", "2026-10-12"]:
            db.set_attendance(self.stats, d, "absent")
        for d in ["2026-10-19", "2026-10-26", "2026-11-02"]:
            db.set_attendance(self.stats, d, "late")
        db.set_attendance(self.stats, "2026-11-09", "excused")
        st = attendance.course_status(db.get_course(self.stats))
        self.assertEqual(st["effective_absences"], 3)  # 欠席2 + 遅刻3÷3
        self.assertEqual(st["remaining"], 2)
        self.assertEqual(st["level"], "yellow")

    def test_overwrite_same_day(self):
        db.set_attendance(self.eng, "2026-10-07", "absent")
        db.set_attendance(self.eng, "2026-10-07", "present")
        self.assertEqual(attendance.counts(self.eng)["absent"], 0)

    def test_ranking(self):
        db.set_attendance(self.eng, "2026-10-07", "absent")
        db.set_attendance(self.eng, "2026-10-14", "absent")
        db.set_attendance(self.eng, "2026-10-21", "absent")
        ranking = attendance.risk_ranking()
        self.assertEqual(ranking[0]["course"]["name"], "英語")
        self.assertEqual(ranking[0]["level"], "red")

    def test_class_price(self):
        # 1,100,000 ÷ (2科目 × 15) = 36,666
        self.assertEqual(attendance.class_price(), 36666)

    def test_sessions_on(self):
        # 2026-11-30(月) は統計学だけ。記録前は None、記録後はその status
        sessions = attendance.sessions_on(date(2026, 11, 30))
        self.assertEqual([(s["name"], s["status"]) for s in sessions], [("統計学", None)])
        db.set_attendance(self.stats, "2026-11-30", "late")
        self.assertEqual(attendance.sessions_on(date(2026, 11, 30))[0]["status"], "late")

    def test_sessions_on_cancelled(self):
        db.add_course_change(self.stats, "2026-11-30", "cancel")
        self.assertTrue(attendance.sessions_on(date(2026, 11, 30))[0]["cancelled"])

    def test_course_history(self):
        # 後期は 2026-09-24 から。10/5 までの月曜は 9/28, 10/5 の2回
        db.set_attendance(self.stats, "2026-09-28", "absent")
        db.add_course_change(self.stats, "2026-10-05", "cancel")   # 休講の回は入らない
        db.set_attendance(self.stats, "2026-10-06", "present")     # 月曜以外の記録も入る
        history = attendance.course_history(db.get_course(self.stats), date(2026, 10, 12))
        self.assertEqual(history, [
            {"date": "2026-10-12", "status": None},
            {"date": "2026-10-06", "status": "present"},
            {"date": "2026-09-28", "status": "absent"},
        ])


class TestFixedCosts(Base):
    def test_apply_once(self):
        db.add_fixed_cost("家賃", 50000, 1)
        db.add_fixed_cost("サブスク", 990, 25)
        self.assertEqual(db.apply_fixed_costs(date(2026, 12, 2)), 1)
        self.assertEqual(db.apply_fixed_costs(date(2026, 12, 2)), 0)
        self.assertEqual(db.apply_fixed_costs(date(2026, 12, 31)), 1)

    def test_month_end(self):
        db.add_fixed_cost("月末払い", 1000, 31)
        self.assertEqual(db.apply_fixed_costs(date(2027, 2, 28)), 1)
        rows = db.get_transactions("2027-02-01", "2027-02-28")
        self.assertEqual(rows[0]["date"], "2027-02-28")


if __name__ == "__main__":
    unittest.main()
