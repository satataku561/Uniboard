"""
schedule.py ― 授業の毎週表示と、予定の重なり判定（担当A）

【このファイルの役割】
  1. 授業の「毎回の予定」を作る（構想書 §4-2）
     授業は「後期・月曜・3限」という型だけをデータベースに保存していて、
     毎週の1回1回は保存していません。表示するときに
       「学期の期間のうち、その曜日の日」× 授業
     を計算して作ります。
     → 授業の教室などを直すと、過去・未来の全部の回に自動で反映される。
  2. バイトなどの予定が授業と重なっていないか調べる（構想書 §4-3）

【よく使う関数】
    schedule.items_for_range(start, end)   # 週表示・月表示用：授業＋予定をまとめて返す
    schedule.expand_classes(start, end)    # 授業の回だけ
    schedule.find_overlaps(event)          # 予定と重なる授業のリスト（空なら重なりなし）
  ※ start, end は date 型（例: date(2026, 11, 30)）
"""

from datetime import timedelta

import config
import db
from timeutil import date_range, event_interval, overlaps, parse_date, to_datetime


def semester_of(d):
    """date がどの学期に入っているかを返す。1(前期)、2(後期)、None(休み期間)。"""
    for sem in (1, 2):
        # f"semester{sem}_start" → "semester1_start" / "semester2_start"
        start = db.get_setting(f"semester{sem}_start")
        end = db.get_setting(f"semester{sem}_end")
        if start and end and parse_date(start) <= d <= parse_date(end):
            return sem
    return None


def expand_classes(start_date, end_date, include_cancelled=True):
    """start_date 〜 end_date（両端を含む）にある授業の回をリストで返す。

    include_cancelled=False にすると休講の回を除く（重なり判定などで使う）。

    戻り値の1件の例:
      {"course_id": 2, "name": "統計学", "room": "B305", "teacher": "",
       "date": "2026-11-30", "period_no": 3,
       "start_time": "13:00", "end_time": "14:30",
       "kind": "class",        … 予定(events)と同じように扱えるよう種類をつけている
       "cancelled": False,     … 休講なら True
       "makeup": False}        … 補講なら True
    """
    # 先に必要なデータをまとめて読んでおく（1日ごとにデータベースを読むと遅いため）
    periods = {p["period_no"]: p for p in db.get_periods()}   # {時限: 時限の情報}
    courses = {c["id"]: c for c in db.get_courses()}          # {id: 授業}

    # 休講は (授業id, 日付) の組を set に入れておくと「休講か？」を一瞬で調べられる
    cancels = set()
    makeups = []   # 期間内の補講
    for ch in db.get_course_changes():
        if ch["kind"] == "cancel":
            cancels.add((ch["course_id"], ch["date"]))
        elif start_date.isoformat() <= ch["date"] <= end_date.isoformat():
            # "2026-12-02" 形式の文字列は、大小比較がそのまま日付の前後になる
            makeups.append(ch)

    def make(course, d_str, period_no, cancelled=False, makeup=False):
        """授業の回1件ぶんの dict を作る（この関数の中だけで使う小さな関数）。"""
        p = periods.get(period_no)
        if p is None:
            return None   # 時限の時刻が登録されていなければ表示できない
        return {
            "course_id": course["id"], "name": course["name"],
            "room": course["room"], "teacher": course["teacher"],
            "date": d_str, "period_no": period_no,
            "start_time": p["start_time"], "end_time": p["end_time"],
            "kind": config.KIND_CLASS, "cancelled": cancelled, "makeup": makeup,
        }

    result = []
    # ① いつもの授業：1日ずつ見て、その日の学期・曜日に合う授業を追加
    for d in date_range(start_date, end_date):
        sem = semester_of(d)
        if sem is None:
            continue   # 休み期間
        d_str = d.isoformat()
        for c in courses.values():
            if c["semester"] != sem or c["weekday"] != d.weekday():
                continue
            cancelled = (c["id"], d_str) in cancels
            if cancelled and not include_cancelled:
                continue
            item = make(c, d_str, c["period_no"], cancelled=cancelled)
            if item:
                result.append(item)

    # ② 補講：登録された日時に1回だけ追加（時限の指定がなければいつもの時限）
    for ch in makeups:
        c = courses.get(ch["course_id"])
        if c:
            item = make(c, ch["date"], ch["period_no"] or c["period_no"], makeup=True)
            if item:
                result.append(item)

    # 日付 → 開始時刻 の順に並べる。key= には「何で並べるか」を返す関数を渡す
    result.sort(key=lambda x: (x["date"], x["start_time"]))
    return result


def find_overlaps(event):
    """予定と時間が重なる授業（休講を除く）のリストを返す。重なりがなければ空のリスト。

    event は "date", "start_time", "end_time" を持つ dict。
    日をまたぐ予定（例 火曜22:00〜水曜10:00）は、翌日の授業も調べる。

    使い方:
        hits = schedule.find_overlaps(event)
        if hits:
            messagebox.showwarning("重なり", f"{hits[0]['name']} と重なっています")
    """
    start, end = event_interval(event)
    classes = expand_classes(start.date(), end.date(), include_cancelled=False)
    hits = []
    for cl in classes:
        c_start = to_datetime(cl["date"], cl["start_time"])
        c_end = to_datetime(cl["date"], cl["end_time"])
        if overlaps(start, end, c_start, c_end):
            hits.append(cl)
    return hits


def first_class_after(dt):
    """dt（datetime）より後で、翌日までにある最初の授業を返す。なければ None。

    シミュレーターの「翌朝の最初の授業まで何時間あるか」の計算に使う。
    """
    classes = expand_classes(dt.date(), dt.date() + timedelta(days=1), include_cancelled=False)
    for cl in classes:   # classes は時刻順に並んでいるので、最初に見つかったものが答え
        if to_datetime(cl["date"], cl["start_time"]) >= dt:
            return cl
    return None


def items_for_range(start_date, end_date):
    """カレンダー表示用：授業の回と予定（バイト・サークル・その他）を1つのリストにして返す。

    どの要素にも "kind", "date", "start_time", "end_time", "cancelled" がある。
    kind が "class" なら授業（"name" に科目名）、それ以外は予定（"title" に件名）。
    """
    items = expand_classes(start_date, end_date)
    for ev in db.get_events(start_date.isoformat(), end_date.isoformat()):
        # dict(ev, cancelled=False) は「ev をコピーして cancelled を追加した dict」
        items.append(dict(ev, cancelled=False))
    items.sort(key=lambda x: (x["date"], x["start_time"]))
    return items
