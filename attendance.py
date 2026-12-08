"""
attendance.py ― 出欠の計算（担当C）

【このファイルの役割】
  記録された出欠から、
    - 実質の欠席数（遅刻の換算込み）と、あと何回休めるか（構想書 §4-4）
    - 危険度の色（黄・赤・黒）
    - 単位が危ない順の一覧
    - 授業1コマの値段（独自機能2、構想書 §5(2)）
  を計算します。出欠の記録そのものは db.set_attendance() で行います。

【よく使う関数】
    attendance.course_status(course)   # 1つの授業の状況（残り回数・色など）
    attendance.risk_ranking()          # 全授業を危ない順に並べたリスト
    attendance.class_price()           # 1コマの値段（円）
"""

import config
import db


def counts(course_id):
    """その授業の出欠を種類ごとに数える。

    戻り値の例: {"present": 8, "absent": 2, "late": 3, "excused": 1}
    """
    # まず全部 0 の dict を作る（記録が1件もない種類も 0 として出すため）
    result = {k: 0 for k in config.ATTENDANCE_LABELS}
    for row in db.get_attendance(course_id):
        result[row["status"]] += 1
    return result


def effective_absences(course, c=None):
    """実質の欠席数 ＝ 欠席回数 ＋ (遅刻回数 ÷ 遅刻換算数) の切り捨て。公欠は数えない。

    例: 欠席2回・遅刻4回・「遅刻3回で欠席1回」→ 2 + 4//3 = 3回
    course は授業の dict。c に counts() の結果を渡すと数え直しを省ける。
    """
    c = c or counts(course["id"])
    per = course["lates_per_absence"] or 0
    # per が 0 のときは換算しない（0 で割るとエラーになるのでここで分ける）
    return c["absent"] + (c["late"] // per if per > 0 else 0)


def risk_level(remaining):
    """残り回数から危険度を決める。色は config.RISK_COLORS を参照。

    残り0回以下 → "black"（上限に到達・単位危険）
    残り1回     → "red"
    残り2回     → "yellow"
    それ以上    → "ok"
    """
    if remaining <= 0:
        return "black"
    if remaining == 1:
        return "red"
    if remaining == 2:
        return "yellow"
    return "ok"


def course_status(course):
    """1つの授業の出欠の状況をまとめて dict で返す。

    戻り値:
      course             … 授業の dict
      counts             … 種類ごとの回数（counts() の結果）
      effective_absences … 実質の欠席数
      remaining          … あと何回休めるか（マイナスなら超えている）
      level              … 危険度（"ok" / "yellow" / "red" / "black"）
    """
    c = counts(course["id"])
    eff = effective_absences(course, c)
    remaining = course["absence_limit"] - eff
    return {
        "course": course,
        "counts": c,
        "effective_absences": eff,
        "remaining": remaining,
        "level": risk_level(remaining),
    }


def risk_ranking(semester=None):
    """全授業を「単位が危ない順」に並べた course_status() のリストを返す。

    並べ方: 残り回数が少ない順。同じなら実質の欠席数が多い順。
    semester に 1 か 2 を渡すと、その学期の授業だけ。
    """
    statuses = [course_status(c) for c in db.get_courses(semester)]
    # 欠席数は「多い順」にしたいので、マイナスをつけて小さい順に並べている
    statuses.sort(key=lambda s: (s["remaining"], -s["effective_absences"]))
    return statuses


def class_price():
    """授業1コマの値段（円）を返す。授業や学費が未登録なら None。

    計算式: 年間学費 ÷ (登録した授業の数 × 15回)
    授業は「曜日・時限ごとに1件」で登録しているので、前期と後期の授業を全部数えると
    「週のコマ数 × 2学期」と同じになる。
    例: 年間110万円、前期12件＋後期12件 → 1,100,000 ÷ (24 × 15) = 3,055円
    """
    tuition = db.get_int_setting("tuition_per_year")
    n = len(db.get_courses())
    if n == 0 or tuition <= 0:
        return None
    return tuition // (n * config.CLASSES_PER_SEMESTER)


def absence_cost(semester=None):
    """欠席した回の合計金額（＝ 1コマの値段 × 欠席回数）。公欠と遅刻は含めない。

    出欠画面の「今学期のサボり合計 ◯円」に使う。
    """
    price = class_price()
    if price is None:
        return 0
    total_absent = sum(counts(c["id"])["absent"] for c in db.get_courses(semester))
    return price * total_absent
