"""
sample_data.py ― 動作確認・発表デモ用のサンプルデータを入れる（担当C）

【実行のしかた】
    python sample_data.py

【注意】
  今ある uniboard.db を削除して作り直します。自分で入れたデータも消えるので注意。

【入るデータ】
  - 後期の授業 9件（月〜金）
  - バイト先 2件（カフェ・居酒屋）と、過去60日〜2週間先までのシフト
  - 木曜のサークル、2週間以内にある忘年会（予算4,000円）
  - 毎日の支出（ランダム）、仕送り、固定費（家賃・サブスク・スマホ代）
  - 出欠（統計学とドイツ語は欠席が多めで「危ない」状態になる）
"""

import os
import random
from datetime import date, timedelta

import db
import schedule

# 乱数の種を固定する。毎回同じ「ランダム」なデータになるので、結果を比べやすい
random.seed(1)


def main():
    # 古いデータベースを消して作り直す
    if os.path.exists(db._db_path):
        os.remove(db._db_path)
    db.init_db()
    db.set_setting("monthly_budget", 60000)

    # ---------- 授業 ----------
    # (科目名, 曜日 0=月〜4=金, 時限, 教室, 欠席上限)
    courses = [
        ("英語コミュニケーション", 0, 1, "A201", 4),
        ("統計学", 0, 3, "B305", 5),
        ("経済学入門", 1, 2, "C101", 5),
        ("英語コミュニケーション", 2, 1, "A201", 4),
        ("統計学演習", 2, 3, "B305", 4),
        ("経済学入門", 3, 2, "C101", 5),
        ("第二外国語(ドイツ語)", 3, 4, "D402", 3),
        ("プログラミング基礎", 4, 1, "PC室1", 5),
        ("心理学", 4, 3, "E201", 5),
    ]
    for name, wd, period, room, limit in courses:
        db.add_course(name, 2, wd, period, room=room, absence_limit=limit)   # 2 = 後期

    # ---------- バイト先・固定費 ----------
    cafe = db.add_job("カフェ", 1100, transport_per_day=0, is_main=True)
    izakaya = db.add_job("居酒屋", 1200, transport_per_day=400)

    db.add_fixed_cost("家賃", 45000, 1, "固定費")
    db.add_fixed_cost("動画サブスク", 990, 15, "固定費")
    db.add_fixed_cost("スマホ代", 2500, 27, "固定費")

    # ---------- 予定と支出（60日前 〜 14日後 を1日ずつ） ----------
    today = date.today()
    start = today - timedelta(days=60)
    d = start
    while d <= today + timedelta(days=14):
        wd = d.weekday()
        if wd in (1, 2):   # 火・水：カフェ
            db.add_event("job", "カフェ", d.isoformat(), "18:00", "22:00", job_id=cafe)
        if wd == 4:        # 金：居酒屋（深夜あり・休憩30分）
            db.add_event("job", "居酒屋", d.isoformat(), "18:00", "24:00", job_id=izakaya,
                         break_start="21:00", break_minutes=30)
        if wd == 5:        # 土：カフェ（休憩45分）
            db.add_event("job", "カフェ", d.isoformat(), "10:00", "16:00", job_id=cafe,
                         break_start="13:00", break_minutes=45)
        if wd == 3:        # 木：サークル
            db.add_event("circle", "テニスサークル", d.isoformat(), "18:00", "20:30")
        if d < today:
            # 過去の日には 1〜3件の支出をランダムに入れる
            for _ in range(random.randint(1, 3)):
                # (カテゴリ, 最小金額, 最大金額) から1つ選ぶ
                cat, lo, hi = random.choice([("食費", 400, 1200), ("食費", 300, 800),
                                             ("娯楽", 500, 3000), ("交通費", 200, 600),
                                             ("交際費", 1000, 4000)])
                # randrange(lo, hi, 10) は 10円単位の金額になる
                db.add_transaction(d.isoformat(), random.randrange(lo, hi, 10), "expense", cat)
        d += timedelta(days=1)

    # 10日後の忘年会（予算つき → 残り使える額から引かれる）
    db.add_event("circle", "サークル忘年会", (today + timedelta(days=10)).isoformat(),
                 "19:00", "22:00", budget=4000)
    # 今月1日に仕送り
    db.add_transaction(today.replace(day=1).isoformat(), 30000, "income", "仕送り")

    # ---------- 固定費（2か月前・1か月前・今月の分） ----------
    for back in (60, 30, 0):
        m = today - timedelta(days=back)
        # 過去の月は28日として記録（支払日の27日までを過ぎた扱いにするため）
        db.apply_fixed_costs(m if back == 0 else m.replace(day=28))

    # ---------- 出欠（昨日までの授業） ----------
    for cl in schedule.expand_classes(start, today - timedelta(days=1), include_cancelled=False):
        status = "present"
        if cl["name"] == "統計学" and random.random() < 0.5:         # 統計学は半分くらい欠席
            status = "absent"
        elif cl["name"] == "第二外国語(ドイツ語)" and random.random() < 0.3:
            status = random.choice(["absent", "late"])
        elif random.random() < 0.05:                                 # ほかもたまに遅刻
            status = "late"
        db.set_attendance(cl["course_id"], cl["date"], status)

    print("サンプルデータを入れました:", db._db_path)


if __name__ == "__main__":
    main()
