"""
salary.py ― 給料の計算（担当B）

【このファイルの役割】
  バイトのシフトから給料を計算します。計算ルールは 構想書 §4-1 のとおりです。
    - 22:00〜翌5:00 は深夜割増（初期値 25%増し）
    - 終了が開始より前なら日をまたいだシフト（例 20:00〜翌2:00）
    - 休憩時間は除く
    - 1円未満は切り捨て
  ほかに、月・年の合計、扶養ラインまでの残り、実質時給、
  「支出＝バイト何分ぶん？」の換算（独自機能1）もここにあります。

【よく使う関数】
    salary.calc_shift_pay(event, job)   # シフト1回の給料の内訳
    salary.monthly_pay(2026, 12)        # 12月のバイト代の合計
    salary.fuyo_status(2026)            # 扶養ラインまであといくらか
    salary.effective_hourly_wage()      # 実質時給
    salary.to_work_minutes(770, 1100)   # → 42（770円はバイト42分ぶん）

【テスト】
  tests/test_salary.py に、構想書のテストケースが入っています。
  計算を変えたら  python -m unittest discover tests  で確認してください。
"""

from datetime import date, timedelta

import config
import db
from timeutil import event_interval, month_range, to_datetime


def _is_night(dt):
    """その時刻（datetime）が深夜帯（22:00〜翌5:00）なら True。"""
    return dt.hour >= config.NIGHT_START_HOUR or dt.hour < config.NIGHT_END_HOUR


def _break_interval(event, start, end):
    """休憩の (開始, 終了) を datetime の組で返す。休憩がなければ None。

    start, end はシフトの開始・終了（datetime）。
    - 休憩開始時刻 break_start があれば、その時刻から break_minutes 分
    - なければ、シフトの真ん中に休憩があるとみなす
    """
    # event.get("キー") は、キーがなくてもエラーにならず None を返す
    # 「or 0」で None を 0 に置き換えている
    minutes = event.get("break_minutes") or 0
    if minutes <= 0:
        return None
    if event.get("break_start"):
        b_start = to_datetime(event["date"], event["break_start"])
        # 例: 20:00〜翌4:00 のシフトで休憩 01:00 → その日の 1:00 ではなく翌日の 1:00
        if b_start < start:
            b_start += timedelta(days=1)
    else:
        # 実際に働く時間の半分だけ進んだところから休憩開始
        work = (end - start) - timedelta(minutes=minutes)
        b_start = start + work / 2
    return b_start, b_start + timedelta(minutes=minutes)


def work_minutes(event):
    """シフトの (通常の分数, 深夜の分数) を返す。休憩は除く。

    【やり方】
      開始から終了まで1分ずつ進めて、その1分が
        休憩中 → 数えない
        深夜帯 → 深夜に +1
        それ以外 → 通常に +1
      とする。単純だけど、日またぎや深夜中の休憩もまとめて正しく数えられる。
      （1日最大1440回のループなので、速さは気にしなくてよい）
    """
    start, end = event_interval(event)
    brk = _break_interval(event, start, end)
    normal = night = 0
    t = start
    one = timedelta(minutes=1)
    while t < end:
        in_break = brk is not None and brk[0] <= t < brk[1]
        if not in_break:
            if _is_night(t):
                night += 1
            else:
                normal += 1
        t += one
    return normal, night


def calc_shift_pay(event, job):
    """シフト1回の給料を計算して、内訳を dict で返す。

    引数:
      event … 予定の dict（"date", "start_time", "end_time", "break_start", "break_minutes"）
      job   … バイト先の dict（"hourly_wage", "night_rate", "transport_per_day"）

    戻り値の例（時給1,100円・18:00〜24:00・交通費なし）:
      {"normal_minutes": 240, "night_minutes": 120,
       "normal_pay": 4400, "night_pay": 2750, "night_wage": 1375,
       "transport": 0, "wage_total": 7150, "total": 7150}

    1円未満は「通常分」「深夜分」それぞれで切り捨てる。
    こうすると、画面に出す内訳の合計と total が必ず一致する。
    """
    normal_min, night_min = work_minutes(event)
    wage = job["hourly_wage"]
    # 0.25 → 25 のように「%」の整数にする。
    # 小数のまま計算すると誤差が出ることがある（例 0.1 + 0.2 が 0.30000000000000004 になる）ので、
    # 整数だけで計算して、最後に // （割り算の切り捨て）で円未満を切り捨てる。
    rate_pct = round((job.get("night_rate") or 0) * 100)
    normal_pay = normal_min * wage // 60                              # 分 × 時給 ÷ 60
    night_pay = night_min * wage * (100 + rate_pct) // (60 * 100)     # 分 × 時給 × 1.25 ÷ 60
    transport = job.get("transport_per_day") or 0
    return {
        "normal_minutes": normal_min,                      # 通常の勤務時間（分）
        "night_minutes": night_min,                        # 深夜の勤務時間（分）
        "normal_pay": normal_pay,                          # 通常分の給料
        "night_pay": night_pay,                            # 深夜分の給料
        "night_wage": wage * (100 + rate_pct) // 100,      # 深夜の時給（内訳の表示用）
        "transport": transport,                            # 交通費
        "wage_total": normal_pay + night_pay,              # 交通費を除いた給料（扶養の判定用）
        "total": normal_pay + night_pay + transport,       # 合計（家計簿の収入として使う）
    }


def shift_pays(start_date, end_date):
    """期間内のバイト予定と、その給料の内訳をまとめて返す。

    引数は date 型。戻り値は (予定, バイト先, 給料の内訳) の組のリスト。
    使い方:
        for ev, job, pay in shift_pays(date(2026,12,1), date(2026,12,31)):
            print(ev["date"], job["name"], pay["total"])
    """
    # バイト先を {id: バイト先} の dict にしておくと、job_id からすぐ取り出せる
    jobs = {j["id"]: j for j in db.get_jobs()}
    result = []
    for ev in db.get_events(start_date.isoformat(), end_date.isoformat(), kind=config.KIND_JOB):
        job = jobs.get(ev["job_id"])
        if job is None:
            continue   # バイト先が削除されている予定は計算できないので飛ばす
        result.append((ev, job, calc_shift_pay(ev, job)))
    return result


def total_pay(start_date, end_date, include_transport=True):
    """期間内のバイト代の合計。include_transport=False なら交通費を除く。"""
    key = "total" if include_transport else "wage_total"
    # _ は「使わない値」という意味でよく使う名前
    return sum(pay[key] for _, _, pay in shift_pays(start_date, end_date))


def monthly_pay(year, month):
    """その月のバイト代の合計（交通費込み）。

    これから入っているシフトも含めた「見込み」の金額。
    給料はシフトの開始日の月に数える（日またぎで翌月になっても開始日の月）。
    """
    # *month_range(...) で (初日, 末日) の組を2つの引数に展開して渡している
    return total_pay(*month_range(year, month))


def yearly_pay_for_fuyo(year):
    """扶養の判定に使う、その年（1〜12月）の交通費を除いたバイト代。"""
    return total_pay(date(year, 1, 1), date(year, 12, 31), include_transport=False)


def fuyo_status(year, today=None):
    """扶養ラインまでの状況を dict で返す。

    戻り値:
      limit      … 扶養ライン（設定の fuyo_limit）
      earned     … 今年のバイト代（交通費を除く）
      remaining  … 残り金額（マイナスなら超えている）
      hours_left … あと何時間働けるか（メインのバイト先の時給で計算）
      level      … "ok" / "yellow"(残り10%未満) / "red"(超えた)
    """
    limit = db.get_int_setting("fuyo_limit")
    earned = yearly_pay_for_fuyo(year)
    remaining = limit - earned
    main = db.get_main_job()
    hours_left = remaining / main["hourly_wage"] if main and remaining > 0 else 0
    if remaining < 0:
        level = "red"
    elif limit and remaining < limit * 0.1:
        level = "yellow"
    else:
        level = "ok"
    return {"limit": limit, "earned": earned, "remaining": remaining,
            "hours_left": hours_left, "level": level}


def effective_hourly_wage(today=None):
    """実質時給 ＝ 過去3か月（90日）の 給料の合計 ÷ 勤務時間。

    深夜手当や複数のバイト先も含めた「自分が実際に稼ぐペース」になる。
    過去のシフトがなければメインのバイト先の時給を、バイト先もなければ None を返す。
    """
    today = today or date.today()   # 引数がなければ今日
    # 昨日までのシフトだけを見る（未来のシフトはまだ働いていないので含めない）
    pays = shift_pays(today - timedelta(days=90), today - timedelta(days=1))
    minutes = sum(p["normal_minutes"] + p["night_minutes"] for _, _, p in pays)
    if minutes > 0:
        return sum(p["wage_total"] for _, _, p in pays) * 60 / minutes
    main = db.get_main_job()
    return main["hourly_wage"] if main else None


def to_work_minutes(amount, hourly_wage):
    """支出を「バイト何分ぶんか」に換算する（独自機能1）。分未満は四捨五入。

    例: to_work_minutes(770, 1100) → 42
    時給がわからない（None や 0）ときは None を返す。
    """
    if not hourly_wage:
        return None
    return round(amount / hourly_wage * 60)


def format_minutes(minutes):
    """分を見やすい文字列にする。例: 42 → "42分"、125 → "2時間05分" """
    h, m = divmod(minutes, 60)   # divmod は (商, 余り) を返す
    return f"{h}時間{m:02d}分" if h else f"{m}分"   # :02d は「2桁で0埋め」
