"""
timeutil.py ― 日付・時刻の計算をまとめたファイル（担当C）

【このファイルの役割】
  データベースには日付を "2026-12-02"、時刻を "18:00" のような「文字列」で保存しています。
  でも文字列のままだと「6時間後は？」「日をまたぐ？」といった計算ができません。
  そこで、文字列を Python の date / datetime 型に変換したり、
  よく使う日付計算をしたりする関数をここに集めています。

【Python の日付の型（おさらい）】
  date      … 日付だけ。    例: date(2026, 12, 2)
  datetime  … 日付＋時刻。  例: datetime(2026, 12, 2, 18, 0)
  timedelta … 時間の長さ。  例: timedelta(hours=6)  → datetime に足し引きできる
"""

from datetime import date, datetime, timedelta


def parse_date(s):
    """文字列 "2026-12-02" を date 型に変換する。"""
    return date.fromisoformat(s)


def to_datetime(date_str, time_str):
    """日付の文字列と時刻の文字列から datetime を作る。

    例: to_datetime("2026-12-02", "18:00") → 2026年12月2日 18:00

    "24:00" や "25:30" のように24以上の時刻も受け付けて、自動で翌日にします。
    （datetime(…, hour=24) はエラーになるので、その日の 0:00 に「◯時間◯分」を
      足すやり方にしています）
    """
    h, m = map(int, time_str.split(":"))   # "18:00" → h=18, m=0
    # その日の 0:00 を作る
    base = datetime.combine(parse_date(date_str), datetime.min.time())
    return base + timedelta(hours=h, minutes=m)


def event_interval(event):
    """予定の (開始, 終了) を datetime の組で返す。

    event は "date", "start_time", "end_time" を持つ dict（db.get_events() の1件など）。

    終了時刻が開始時刻と同じか前なら「日をまたいでいる」とみなして終了を翌日にします。
    例: date="2026-12-04", 20:00〜02:00
        → (12/4 20:00, 12/5 02:00)
    """
    start = to_datetime(event["date"], event["start_time"])
    end = to_datetime(event["date"], event["end_time"])
    if end <= start:
        end += timedelta(days=1)
    return start, end


def overlaps(a_start, a_end, b_start, b_end):
    """2つの時間帯 [a_start, a_end) と [b_start, b_end) が重なっていれば True。

    「Aの開始がBの終了より前」かつ「Bの開始がAの終了より前」なら重なっています。
    ちょうどくっついているだけ（例: 13:00〜14:30 と 14:30〜18:00）は重なりにしません。
    """
    return a_start < b_end and b_start < a_end


def date_range(start, end):
    """start 〜 end（両端を含む）の date を1日ずつ順番に返す。

    使い方:
        for d in date_range(date(2026, 12, 1), date(2026, 12, 7)):
            print(d)   # 12/1, 12/2, … 12/7

    return ではなく yield を使っているので「ジェネレーター」になります。
    for 文で1つずつ取り出せて、全部の日付をリストに作らずに済みます。
    """
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def week_start(d):
    """d を含む週の月曜日を返す。週表示の左端の日を求めるときに使う。

    weekday() は 月=0 〜 日=6 なので、その日数だけ戻ると月曜日になる。
    """
    return d - timedelta(days=d.weekday())


def month_range(year, month):
    """その月の (初日, 末日) を date の組で返す。

    例: month_range(2027, 2) → (2027-02-01, 2027-02-28)
    calendar.monthrange() は (1日の曜日, その月の日数) を返すので、[1] で日数を取る。
    """
    import calendar

    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)
