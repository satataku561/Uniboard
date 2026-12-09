"""
db.py ― データベース（SQLite）の読み書きをまとめたファイル（担当C）

【このファイルの役割】
  アプリのデータはすべて uniboard.db という1つのファイルに保存しています。
  そのファイルを読み書きする処理（SQL）は、このファイルの中だけに書きます。
  ほかのファイルは SQL を直接書かず、ここにある関数を呼んでください。
  → こうしておくと、表の形を変えたときに直す場所がここだけで済みます。

【使い方の例】
    import db
    db.init_db()                                   # 起動時に1回呼ぶ（表がなければ作る）
    job_id = db.add_job("カフェ", 1100)             # バイト先を追加 → 追加した行の id が返る
    db.add_event("job", "カフェ", "2026-12-02", "18:00", "22:00", job_id=job_id)
    events = db.get_events("2026-12-01", "2026-12-07")   # その週の予定を取り出す
    events[0]["title"]                             # → "カフェ"

【データの形のルール】
  - 日付は "2026-12-02"、時刻は "18:00" の文字列（SQLite には日付の型がないため）
  - 金額はすべて整数（円）
  - get_◯◯() 系の関数は「dict のリスト」を返す。1件ずつ row["列名"] で値を取り出せる
  - 表の詳しい中身は 構想書 §7 を参照

【SQL の ? について】
  SQL の中の ? には、あとから params の値が順番に入ります。
  文字列をつなげて SQL を作ると、値に ' などが入っていたときに壊れたり危険だったりするので、
  必ず ? を使って値を渡します。
"""

import os
import sqlite3

import config

# データベースファイルの場所。このファイル(db.py)と同じフォルダの uniboard.db。
# __file__ は「このファイル自身のパス」。どこから起動しても同じ場所を使えるようにしている。
_db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), config.DB_FILE)


def set_db_path(path):
    """保存先のファイルを変える。テストで本番のデータを壊さないために使う。"""
    global _db_path   # 関数の外の変数 _db_path を書き換えるために global が必要
    _db_path = path


def connect():
    """データベースにつなぐ。使い終わったら必ず conn.close() すること。"""
    conn = sqlite3.connect(_db_path)
    # 結果を row["name"] のように列名で取り出せるようにする設定
    conn.row_factory = sqlite3.Row
    # 「存在しない授業の出欠」などを入れられないようにする設定（SQLite は初期状態でオフ）
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _query(sql, params=()):
    """SELECT 文を実行して、結果を dict のリストで返す（このファイルの中だけで使う）。

    関数名の先頭の _ は「このファイルの中だけで使う関数です」という目印。
    """
    conn = connect()
    # try / finally：途中でエラーが起きても、finally の中は必ず実行される。
    # 接続を閉じ忘れると、Windows ではファイルがロックされたままになるため。
    # （sqlite3 の with 文は接続を閉じてくれないので、ここでは使わない）
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _execute(sql, params=()):
    """INSERT / UPDATE / DELETE 文を実行する（このファイルの中だけで使う）。

    INSERT のときは、追加した行の id を返す。
    """
    conn = connect()
    try:
        # with conn: の中でエラーがなければ自動で保存（commit）、エラーなら取り消し（rollback）
        with conn:
            cur = conn.execute(sql, params)
            return cur.lastrowid
    finally:
        conn.close()


# ============================================================
# 表（テーブル）の定義
# ============================================================
# CREATE TABLE IF NOT EXISTS … 表がまだなければ作る（すでにあれば何もしない）
# INTEGER PRIMARY KEY AUTOINCREMENT … 1, 2, 3 … と自動で番号(id)が振られる
# REFERENCES courses(id) … 「courses 表の id のどれか」しか入れられない（つながりを守る）
# ON DELETE CASCADE … 親（授業）を消すと、子（その授業の出欠など）も一緒に消える
# ON DELETE SET NULL … 親を消すと、子の参照だけ空(NULL)にする（子の行は残る）
SCHEMA = """
-- 設定：キーと値のペア（例: monthly_budget = 60000）
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT
);

-- 時限ごとの開始・終了時刻
CREATE TABLE IF NOT EXISTS periods (
  period_no  INTEGER PRIMARY KEY,   -- 1, 2, 3 …
  start_time TEXT NOT NULL,         -- "09:00"
  end_time   TEXT NOT NULL          -- "10:30"
);

-- 授業（毎週の授業の「型」。毎回の授業は保存せず schedule.py で計算する）
CREATE TABLE IF NOT EXISTS courses (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  name              TEXT NOT NULL,     -- 科目名
  semester          INTEGER NOT NULL,  -- 1=前期, 2=後期
  weekday           INTEGER NOT NULL,  -- 0=月 〜 6=日
  period_no         INTEGER NOT NULL,  -- 時限
  room              TEXT,              -- 教室
  teacher           TEXT,              -- 教員
  absence_limit     INTEGER DEFAULT 5, -- 欠席の上限回数
  lates_per_absence INTEGER DEFAULT 3, -- 遅刻何回で欠席1回か（0なら換算しない）
  memo              TEXT
);

-- 休講・補講
CREATE TABLE IF NOT EXISTS course_changes (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  date      TEXT NOT NULL,     -- 休講の日 / 補講の日
  kind      TEXT NOT NULL,     -- 'cancel'(休講) / 'makeup'(補講)
  period_no INTEGER            -- 補講の時限（休講のときは空）
);

-- バイト先
CREATE TABLE IF NOT EXISTS jobs (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  name              TEXT NOT NULL,
  hourly_wage       INTEGER NOT NULL,  -- 時給（円）
  night_rate        REAL DEFAULT 0.25, -- 深夜割増率（0.25 = 25%増し）
  transport_per_day INTEGER DEFAULT 0, -- 1日あたりの交通費（円）
  is_main           INTEGER DEFAULT 0  -- メインのバイト先なら 1
);

-- 予定（バイト・サークル・その他。授業はここに入れない）
CREATE TABLE IF NOT EXISTS events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  kind          TEXT NOT NULL,      -- 'job' / 'circle' / 'other'
  title         TEXT NOT NULL,
  date          TEXT NOT NULL,      -- 開始日
  start_time    TEXT NOT NULL,
  end_time      TEXT NOT NULL,      -- 開始より前なら翌日扱い（日またぎ）
  job_id        INTEGER REFERENCES jobs(id),  -- バイトのときだけ使う
  break_start   TEXT,               -- 休憩の開始時刻（バイトのみ・空でもよい）
  break_minutes INTEGER DEFAULT 0,  -- 休憩の長さ（分）
  budget        INTEGER DEFAULT 0,  -- 予算＝支出見込み（飲み会代など）
  memo          TEXT
);

-- 固定費（家賃・サブスクなど毎月かかるもの）
CREATE TABLE IF NOT EXISTS fixed_costs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL,
  amount       INTEGER NOT NULL,
  category     TEXT DEFAULT '固定費',
  day_of_month INTEGER NOT NULL,   -- 毎月何日に払うか（31なら月末）
  active       INTEGER DEFAULT 1   -- 1=有効, 0=解約済み
);

-- 収支（手入力した収入・支出と、固定費の自動記録）
-- ※ バイト代はここに入れない。シフトから毎回計算する（ズレ防止のため）
CREATE TABLE IF NOT EXISTS transactions (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  date     TEXT NOT NULL,
  amount   INTEGER NOT NULL,     -- 金額（収入も支出も正の数で入れる）
  type     TEXT NOT NULL,        -- 'income'(収入) / 'expense'(支出)
  category TEXT NOT NULL,
  memo     TEXT,
  event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,      -- 予定から記録したとき
  fixed_id INTEGER REFERENCES fixed_costs(id) ON DELETE SET NULL  -- 固定費の自動記録のとき
);

-- 出欠（1つの授業の1日につき1件。PRIMARY KEY が2列なので同じ日は2件入らない）
CREATE TABLE IF NOT EXISTS attendance (
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  date      TEXT NOT NULL,
  status    TEXT NOT NULL,   -- 'present' / 'absent' / 'late' / 'excused'
  PRIMARY KEY (course_id, date)
);
"""


def init_db():
    """表を作り、初期データ（時限の時刻・設定）を入れる。

    起動時に毎回呼んでOK。表やデータがすでにあれば何もしない。
    INSERT OR IGNORE … 同じキーの行がすでにあれば無視する（ユーザーが変えた値を上書きしない）
    """
    conn = connect()
    try:
        with conn:
            conn.executescript(SCHEMA)   # 複数の SQL 文をまとめて実行
            # executemany：リストの1件ずつに同じ SQL を実行する
            conn.executemany(
                "INSERT OR IGNORE INTO periods VALUES (?, ?, ?)", config.DEFAULT_PERIODS
            )
            conn.executemany(
                "INSERT OR IGNORE INTO settings VALUES (?, ?)",
                config.DEFAULT_SETTINGS.items(),   # dict の (キー, 値) の組を順に渡す
            )
    finally:
        conn.close()


# ============================================================
# 設定
# ============================================================

def get_setting(key, default=None):
    """設定の値を文字列で返す。なければ default。

    例: get_setting("semester2_start") → "2026-09-24"
    """
    rows = _query("SELECT value FROM settings WHERE key = ?", (key,))
    # (key,) のように要素1つでも最後にカンマが必要（カンマがないとタプルにならない）
    return rows[0]["value"] if rows else default


def get_int_setting(key, default=0):
    """設定の値を整数で返す。金額や時間など数値の設定に使う。

    例: get_int_setting("monthly_budget") → 60000
    """
    value = get_setting(key)
    return int(value) if value not in (None, "") else default


def set_setting(key, value):
    """設定の値を保存する（なければ追加、あれば上書き）。数値を渡してもOK。"""
    _execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))


# ============================================================
# 時限
# ============================================================

def get_periods():
    """全時限のリスト。例: [{"period_no": 1, "start_time": "09:00", "end_time": "10:30"}, …]"""
    return _query("SELECT * FROM periods ORDER BY period_no")


def set_period(period_no, start_time, end_time):
    """時限の時刻を変える（なければ追加）。"""
    _execute("INSERT OR REPLACE INTO periods VALUES (?, ?, ?)", (period_no, start_time, end_time))


# ============================================================
# 授業
# ============================================================

def get_courses(semester=None):
    """授業のリスト。semester に 1 か 2 を渡すと、その学期の授業だけ返す。"""
    if semester is None:
        return _query("SELECT * FROM courses ORDER BY semester, weekday, period_no")
    return _query(
        "SELECT * FROM courses WHERE semester = ? ORDER BY weekday, period_no", (semester,)
    )


def get_course(course_id):
    """id で授業を1件取り出す。なければ None。"""
    rows = _query("SELECT * FROM courses WHERE id = ?", (course_id,))
    return rows[0] if rows else None


def add_course(name, semester, weekday, period_no, room="", teacher="",
               absence_limit=5, lates_per_absence=3, memo=""):
    """授業を追加して、その id を返す。

    例: add_course("統計学", 2, 0, 3, room="B305")   # 後期・月曜・3限
    週2回ある科目は、曜日ごとに1件ずつ登録する。
    """
    return _execute(
        "INSERT INTO courses (name, semester, weekday, period_no, room, teacher,"
        " absence_limit, lates_per_absence, memo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (name, semester, weekday, period_no, room, teacher, absence_limit, lates_per_absence, memo),
    )


def update_course(course_id, **fields):
    """授業の一部の項目を変える。

    **fields は「名前=値」の形の引数をまとめて dict で受け取る書き方。
    例: update_course(3, room="A101", absence_limit=4)
    """
    _update("courses", course_id, fields)


def delete_course(course_id):
    """授業を削除する（その授業の出欠・休講補講も一緒に消える）。"""
    _execute("DELETE FROM courses WHERE id = ?", (course_id,))


# ============================================================
# 休講・補講
# ============================================================

def get_course_changes(course_id=None):
    """休講・補講のリスト。course_id を渡すとその授業の分だけ。"""
    if course_id is None:
        return _query("SELECT * FROM course_changes ORDER BY date")
    return _query("SELECT * FROM course_changes WHERE course_id = ? ORDER BY date", (course_id,))


def add_course_change(course_id, date, kind, period_no=None):
    """休講か補講を登録する。

    例: add_course_change(3, "2026-12-07", "cancel")              # 12/7 は休講
        add_course_change(3, "2026-12-12", "makeup", period_no=2)  # 12/12 の2限に補講
    """
    if kind not in ("cancel", "makeup"):
        # raise：エラーを起こして処理を止める。間違った値が保存されるのを防ぐ
        raise ValueError("kind は 'cancel' か 'makeup'")
    return _execute(
        "INSERT INTO course_changes (course_id, date, kind, period_no) VALUES (?, ?, ?, ?)",
        (course_id, date, kind, period_no),
    )


def delete_course_change(change_id):
    _execute("DELETE FROM course_changes WHERE id = ?", (change_id,))


# ============================================================
# バイト先
# ============================================================

def get_jobs():
    """バイト先のリスト（メインのバイト先が先頭）。"""
    return _query("SELECT * FROM jobs ORDER BY is_main DESC, id")


def get_job(job_id):
    """id でバイト先を1件取り出す。なければ None。"""
    rows = _query("SELECT * FROM jobs WHERE id = ?", (job_id,))
    return rows[0] if rows else None


def get_main_job():
    """メインのバイト先を返す。メインが決まっていなければ最初に登録したもの。1件もなければ None。"""
    rows = _query("SELECT * FROM jobs ORDER BY is_main DESC, id LIMIT 1")
    return rows[0] if rows else None


def add_job(name, hourly_wage, night_rate=0.25, transport_per_day=0, is_main=False):
    """バイト先を追加して、その id を返す。

    例: add_job("居酒屋", 1200, transport_per_day=400)
    """
    return _execute(
        "INSERT INTO jobs (name, hourly_wage, night_rate, transport_per_day, is_main)"
        " VALUES (?, ?, ?, ?, ?)",
        # SQLite には True/False がないので int() で 1/0 に変換して保存する
        (name, hourly_wage, night_rate, transport_per_day, int(is_main)),
    )


def update_job(job_id, **fields):
    """バイト先の一部の項目を変える。例: update_job(1, hourly_wage=1150)"""
    _update("jobs", job_id, fields)


def delete_job(job_id):
    _execute("DELETE FROM jobs WHERE id = ?", (job_id,))


# ============================================================
# 予定（バイト・サークル・その他）
# ============================================================

def get_events(start_date, end_date, kind=None):
    """start_date 〜 end_date（両端を含む）に始まる予定のリスト。

    日付は文字列で渡す。kind を渡すと、その種類だけ返す。
    例: get_events("2026-12-01", "2026-12-31", kind="job")   # 12月のバイトだけ
    ※ 授業はここには入っていない。授業も含めたいときは schedule.items_for_range() を使う
    """
    sql = "SELECT * FROM events WHERE date BETWEEN ? AND ?"
    params = [start_date, end_date]
    if kind is not None:   # 条件があるときだけ SQL に付け足す
        sql += " AND kind = ?"
        params.append(kind)
    return _query(sql + " ORDER BY date, start_time", params)


def get_event(event_id):
    """id で予定を1件取り出す。なければ None。"""
    rows = _query("SELECT * FROM events WHERE id = ?", (event_id,))
    return rows[0] if rows else None


def add_event(kind, title, date, start_time, end_time, job_id=None,
              break_start=None, break_minutes=0, budget=0, memo=""):
    """予定を追加して、その id を返す。

    例: バイト   add_event("job", "居酒屋", "2026-12-04", "18:00", "24:00", job_id=2,
                          break_start="21:00", break_minutes=30)
        飲み会   add_event("circle", "忘年会", "2026-12-12", "19:00", "22:00", budget=4000)
    """
    return _execute(
        "INSERT INTO events (kind, title, date, start_time, end_time, job_id,"
        " break_start, break_minutes, budget, memo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, title, date, start_time, end_time, job_id,
         break_start, break_minutes, budget, memo),
    )


def update_event(event_id, **fields):
    """予定の一部の項目を変える。例: update_event(5, end_time="23:00")"""
    _update("events", event_id, fields)


def delete_event(event_id):
    _execute("DELETE FROM events WHERE id = ?", (event_id,))


# ============================================================
# 収支（家計簿）
# ============================================================

def get_transactions(start_date, end_date, type_=None):
    """start_date 〜 end_date（両端を含む）の収支のリスト。

    type_ に "income" か "expense" を渡すと、収入だけ／支出だけを返す。
    （type は Python の組み込み関数の名前なので、かぶらないよう type_ にしている）
    """
    sql = "SELECT * FROM transactions WHERE date BETWEEN ? AND ?"
    params = [start_date, end_date]
    if type_ is not None:
        sql += " AND type = ?"
        params.append(type_)
    return _query(sql + " ORDER BY date, id", params)


def add_transaction(date, amount, type_, category, memo="", event_id=None, fixed_id=None):
    """収入か支出を追加して、その id を返す。金額は収入・支出どちらも正の数で渡す。

    例: add_transaction("2026-12-02", 770, "expense", "食費", "ランチ")
    """
    if type_ not in ("income", "expense"):
        raise ValueError("type_ は 'income' か 'expense'")
    return _execute(
        "INSERT INTO transactions (date, amount, type, category, memo, event_id, fixed_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (date, amount, type_, category, memo, event_id, fixed_id),
    )


def delete_transaction(transaction_id):
    _execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))


# ============================================================
# 固定費
# ============================================================

def get_fixed_costs(active_only=True):
    """固定費のリスト。active_only=False にすると解約済みのものも含める。"""
    sql = "SELECT * FROM fixed_costs"
    if active_only:
        sql += " WHERE active = 1"
    return _query(sql + " ORDER BY day_of_month")


def add_fixed_cost(name, amount, day_of_month, category="固定費"):
    """固定費を追加する。例: add_fixed_cost("家賃", 45000, 1)   # 毎月1日に45,000円"""
    return _execute(
        "INSERT INTO fixed_costs (name, amount, category, day_of_month) VALUES (?, ?, ?, ?)",
        (name, amount, category, day_of_month),
    )


def update_fixed_cost(fixed_id, **fields):
    """固定費の一部の項目を変える。解約したら update_fixed_cost(id, active=0)。"""
    _update("fixed_costs", fixed_id, fields)


def delete_fixed_cost(fixed_id):
    """固定費を削除する。家計簿に記録済みの支出は残る（fixed_id だけ空になる）。"""
    _execute("DELETE FROM fixed_costs WHERE id = ?", (fixed_id,))


def apply_fixed_costs(today):
    """今月の固定費を家計簿に自動で記録する。記録した件数を返す。

    today は date 型。main.py が起動時に呼ぶ。
    記録するのは「支払日を過ぎていて」「今月まだ記録していない」固定費だけなので、
    何度呼んでも二重に記録されない。
    支払日が31日で、その月が30日までしかないときは月末(30日)に記録する。
    """
    import calendar

    last_day = calendar.monthrange(today.year, today.month)[1]   # 今月の日数
    month_start = today.replace(day=1).isoformat()               # 今月1日（文字列）
    month_end = today.replace(day=last_day).isoformat()          # 今月末日（文字列）
    count = 0
    for fc in get_fixed_costs():
        day = min(fc["day_of_month"], last_day)   # 31日払い → 2月なら28日
        if day > today.day:
            continue   # まだ支払日が来ていない
        # 今月すでにこの固定費を記録したか？（fixed_id で見分ける）
        already = _query(
            "SELECT 1 FROM transactions WHERE fixed_id = ? AND date BETWEEN ? AND ?",
            (fc["id"], month_start, month_end),
        )
        if already:
            continue
        add_transaction(today.replace(day=day).isoformat(), fc["amount"], "expense",
                        fc["category"], fc["name"], fixed_id=fc["id"])
        count += 1
    return count


# ============================================================
# 出欠
# ============================================================

def get_attendance(course_id=None):
    """出欠の記録のリスト。course_id を渡すとその授業の分だけ。"""
    if course_id is None:
        return _query("SELECT * FROM attendance ORDER BY date")
    return _query("SELECT * FROM attendance WHERE course_id = ? ORDER BY date", (course_id,))


def set_attendance(course_id, date, status):
    """出欠を記録する。同じ授業・同じ日の記録がすでにあれば上書きする（押し間違いの修正用）。

    status は "present"(出席) / "absent"(欠席) / "late"(遅刻) / "excused"(公欠)
    例: set_attendance(3, "2026-12-07", "absent")
    """
    if status not in config.ATTENDANCE_LABELS:
        raise ValueError(f"status が不正: {status}")
    _execute("INSERT OR REPLACE INTO attendance VALUES (?, ?, ?)", (course_id, date, status))


def delete_attendance(course_id, date):
    """出欠の記録を取り消す（未記録の状態に戻す）。"""
    _execute("DELETE FROM attendance WHERE course_id = ? AND date = ?", (course_id, date))


# ============================================================
# 共通：更新処理
# ============================================================

# 表ごとに「update_◯◯() で変えてよい列」の一覧。
# id などを書き換えたり、列名の打ち間違いに気づかなかったりするのを防ぐため。
_UPDATABLE = {
    "courses": {"name", "semester", "weekday", "period_no", "room", "teacher",
                "absence_limit", "lates_per_absence", "memo"},
    "jobs": {"name", "hourly_wage", "night_rate", "transport_per_day", "is_main"},
    "events": {"kind", "title", "date", "start_time", "end_time", "job_id",
               "break_start", "break_minutes", "budget", "memo"},
    "fixed_costs": {"name", "amount", "category", "day_of_month", "active"},
}


def _update(table, row_id, fields):
    """update_course() などの中身。fields の列だけを UPDATE する。

    例: _update("jobs", 1, {"hourly_wage": 1150, "name": "カフェ本店"})
        → UPDATE jobs SET hourly_wage = ?, name = ? WHERE id = ?
    """
    # 集合の引き算で「変えてはいけない列」が混ざっていないか調べる
    bad = set(fields) - _UPDATABLE[table]
    if bad:
        raise ValueError(f"{table} に存在しない項目: {bad}")
    if not fields:
        return   # 変える項目がなければ何もしない
    cols = ", ".join(f"{k} = ?" for k in fields)   # → "hourly_wage = ?, name = ?"
    # *fields.values() で dict の値を展開して、最後に row_id を付け足す
    _execute(f"UPDATE {table} SET {cols} WHERE id = ?", (*fields.values(), row_id))
