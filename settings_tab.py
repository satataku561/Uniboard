"""
settings_tab.py ― 設定タブ（担当C）

【画面の構成】
  タブの中にさらにタブ（Notebook）を作り、項目ごとに分けている。
    基本       … 学期の期間・月の予算・学費・扶養ライン・週の勤務時間の上限
    時限       … 時限ごとの開始・終了時刻
    授業       … 授業の登録・編集・削除
    休講・補講 … 休講と補講の登録
    バイト先   … バイト先の登録・編集・削除
    固定費     … 家賃・サブスクなど毎月かかるもの

【しくみ】
  授業・休講補講・バイト先・固定費の画面は、どれも「一覧＋入力欄＋ボタン」の同じ形なので、
  RecordEditor という部品を1つ作り、「どんな入力欄があるか（Field）」だけを変えて使い回している。
"""

import sqlite3
import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk

import config
import db
import schedule
from timeutil import parse_date

SEMESTERS = {"前期": 1, "後期": 2}
WEEKDAYS = {label: i for i, label in enumerate(config.WEEKDAY_LABELS)}   # {"月": 0, …}


def build(parent):
    """main.py から呼ばれる。設定タブの画面を作って返す。"""
    frame = ttk.Frame(parent, padding=10)
    inner = ttk.Notebook(frame)
    inner.pack(fill="both", expand=True)
    inner.add(BasicPage(inner), text="基本")
    inner.add(PeriodPage(inner), text="時限")
    inner.add(course_editor(inner), text="授業")
    inner.add(change_editor(inner), text="休講・補講")
    inner.add(job_editor(inner), text="バイト先")
    inner.add(fixed_cost_editor(inner), text="固定費")
    return frame


# ============================================================
# 入力のチェック
# ============================================================
# おかしな入力のときは ValueError を起こす。メッセージはそのまま画面に出す。

def check_date(text, label):
    """"2026-04-06" の形の日付かを調べて、そのまま返す。"""
    try:
        return parse_date(text.strip()).isoformat()
    except ValueError:
        # from None：元のエラー（英語のメッセージ）を表示に混ぜないための書き方
        raise ValueError(f"「{label}」は 2026-04-06 の形で入力してください") from None


def check_time(text, label):
    """"9:00" や "09:00" を調べて "09:00" の形にそろえて返す。"""
    try:
        h, m = map(int, text.strip().split(":"))
    except ValueError:
        raise ValueError(f"「{label}」は 9:00 の形で入力してください") from None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"「{label}」の時刻がおかしいです")
    return f"{h:02d}:{m:02d}"   # :02d は「2桁にそろえて、足りなければ0で埋める」


class Field:
    """入力欄1つぶんの決まりごと。

    key      … データベースの列名（または設定のキー）
    label    … 画面に出す名前
    kind     … "text"(文字) / "int"(整数) / "percent"(%で入力して小数で保存)
                / "date" / "choice"(プルダウン) / "check"(チェックボックス)
    choices  … プルダウンの選択肢 {表示: 保存する値}。毎回最新にしたいときは dict を返す関数を渡す
    suggest  … 自由に入力もできるプルダウンの候補（int などと一緒に使う）
    """

    def __init__(self, key, label, kind="text", required=False, default="",
                 choices=None, suggest=None, low=None, high=None, width=18):
        self.key, self.label, self.kind = key, label, kind
        self.required, self.default = required, default
        self.choices, self.suggest = choices, suggest
        self.low, self.high, self.width = low, high, width

    def options(self):
        """プルダウンの選択肢。choices が関数なら呼んで最新のものを取る。"""
        return self.choices() if callable(self.choices) else (self.choices or {})

    def read(self, raw):
        """入力欄の中身を、データベースに入れる値に変換する（おかしければ ValueError）。"""
        if self.kind == "check":
            return int(raw)   # True/False → 1/0
        raw = raw.strip()
        if raw == "":
            if self.required:
                raise ValueError(f"「{self.label}」を入力してください")
            return "" if self.kind == "text" else None
        if self.kind == "choice":
            opts = self.options()
            if raw not in opts:
                raise ValueError(f"「{self.label}」は一覧から選んでください")
            return opts[raw]
        if self.kind in ("int", "percent"):
            try:
                n = int(raw.replace(",", ""))   # "60,000" のようにカンマがあってもOK
            except ValueError:
                raise ValueError(f"「{self.label}」は整数で入力してください") from None
            if self.low is not None and n < self.low:
                raise ValueError(f"「{self.label}」は {self.low} 以上にしてください")
            if self.high is not None and n > self.high:
                raise ValueError(f"「{self.label}」は {self.high} 以下にしてください")
            return n / 100 if self.kind == "percent" else n
        if self.kind == "date":
            return check_date(raw, self.label)
        return raw

    def show(self, value):
        """データベースの値を、入力欄に出す形に変換する（read の逆）。"""
        if self.kind == "check":
            return bool(value)
        if value is None:
            return ""
        if self.kind == "choice":
            for label, v in self.options().items():
                if v == value:
                    return label
            return ""
        if self.kind == "percent":
            return str(round(value * 100))
        return str(value)

    def make_widget(self, parent):
        """入力欄の部品と、その値を入れる変数を作って (部品, 変数) を返す。"""
        if self.kind == "check":
            var = tk.BooleanVar(value=bool(self.default))
            return ttk.Checkbutton(parent, variable=var), var
        var = tk.StringVar(value=self.default)
        if self.kind == "choice":
            box = ttk.Combobox(parent, textvariable=var, state="readonly", width=self.width)
            # postcommand：プルダウンを開く直前に呼ばれる。選択肢をいつも最新にする
            box.config(postcommand=lambda: box.config(values=list(self.options())))
            box.config(values=list(self.options()))
            return box, var
        if self.suggest:
            return ttk.Combobox(parent, textvariable=var, values=self.suggest, width=self.width), var
        return ttk.Entry(parent, textvariable=var, width=self.width), var


def make_form(parent, fields, columns=2):
    """fields の入力欄を「名前 入力欄 名前 入力欄 …」の形で並べ、{key: 変数} を返す。"""
    variables = {}
    for i, f in enumerate(fields):
        row, col = divmod(i, columns)   # divmod(5, 2) → (2, 1)：3行目の2列目
        ttk.Label(parent, text=f.label).grid(row=row, column=col * 2, sticky="e", padx=(10, 4), pady=3)
        widget, var = f.make_widget(parent)
        widget.grid(row=row, column=col * 2 + 1, sticky="w", pady=3)
        variables[f.key] = var
    return variables


def show_error(parent, error):
    messagebox.showerror("入力エラー", str(error), parent=parent)


# ============================================================
# 一覧＋入力欄＋ボタン の共通部品
# ============================================================

class RecordEditor(ttk.Frame):
    """授業・休講補講・バイト先・固定費の画面に共通の部品。

    columns … 一覧の列 [(見出し, 行のdict → 表示する文字 の関数, 幅), …]
    fields  … 入力欄 [Field, …]
    load    … 一覧に出す行（dict のリスト。どの行にも "id" がある）を返す関数
    add     … add(values) で追加する関数。values は {列名: 値}
    update  … update(id, values) で変更する関数。None なら「変更」ボタンを出さない
    delete  … delete(id) で削除する関数
    name_of … 行 → 削除の確認に出す名前 の関数
    note    … 画面の下に出す説明
    """

    def __init__(self, parent, columns, fields, load, add, update, delete,
                 name_of, note="", delete_note=""):
        super().__init__(parent, padding=10)
        self.columns, self.fields = columns, fields
        self.load, self.add, self.update, self.delete = load, add, update, delete
        self.name_of, self.delete_note = name_of, delete_note
        self.rows = {}   # {id: 行の dict}

        # ---------- 一覧 ----------
        table = ttk.Frame(self)
        table.pack(fill="both", expand=True)
        keys = [f"c{i}" for i in range(len(columns))]
        self.tree = ttk.Treeview(table, columns=keys, show="headings", selectmode="browse", height=10)
        for key, (heading, _, width) in zip(keys, columns):
            self.tree.heading(key, text=heading)
            self.tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        # 行を選ぶと、その内容が入力欄に入る
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        # ---------- 入力欄 ----------
        form = ttk.LabelFrame(self, text="入力", padding=8)
        form.pack(fill="x", pady=(10, 0))
        self.vars = make_form(form, fields)

        # ---------- ボタン ----------
        buttons = ttk.Frame(self)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="追加", command=self.on_add).pack(side="left")
        if update is not None:
            ttk.Button(buttons, text="選んだ行を変更", command=self.on_update).pack(side="left", padx=6)
        ttk.Button(buttons, text="選んだ行を削除", command=self.on_delete).pack(side="left")
        ttk.Button(buttons, text="入力欄を空にする", command=self.clear).pack(side="right")
        if note:
            ttk.Label(self, text=note, foreground="#666666", wraplength=900,
                      justify="left").pack(anchor="w", pady=(8, 0))

        self.bind("<Map>", lambda e: self.refresh())   # 表示されるたびに最新にする
        self.refresh()

    def refresh(self):
        """一覧を読み直す。選んでいた行がまだあれば、選んだままにする。"""
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.rows = {row["id"]: row for row in self.load()}
        for row_id, row in self.rows.items():
            self.tree.insert("", "end", iid=str(row_id), values=[fn(row) for _, fn, _ in self.columns])
        keep = [iid for iid in selected if self.tree.exists(iid)]
        if keep:
            self.tree.selection_set(keep)

    def selected_id(self):
        """選んでいる行の id。何も選んでいなければメッセージを出して None。"""
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("確認", "一覧から行を選んでください", parent=self)
            return None
        return int(sel[0])

    def on_select(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        row = self.rows[int(sel[0])]
        for f in self.fields:
            self.vars[f.key].set(f.show(row[f.key]))

    def read_form(self):
        """入力欄をすべて読んで {列名: 値} を返す（おかしな入力があれば ValueError）。"""
        return {f.key: f.read(self.vars[f.key].get()) for f in self.fields}

    def clear(self):
        """入力欄を最初の状態に戻し、一覧の選択も外す。"""
        for f in self.fields:
            self.vars[f.key].set(f.show(f.default) if f.kind == "check" else f.default)
        self.tree.selection_remove(*self.tree.selection())

    def on_add(self):
        try:
            self.add(self.read_form())
        except ValueError as e:
            show_error(self, e)
            return
        self.clear()
        self.refresh()

    def on_update(self):
        row_id = self.selected_id()
        if row_id is None:
            return
        try:
            self.update(row_id, self.read_form())
        except ValueError as e:
            show_error(self, e)
            return
        self.refresh()

    def on_delete(self):
        row_id = self.selected_id()
        if row_id is None:
            return
        question = f"「{self.name_of(self.rows[row_id])}」を削除しますか？"
        if self.delete_note:
            question += "\n" + self.delete_note
        if not messagebox.askyesno("削除の確認", question, parent=self):
            return
        try:
            self.delete(row_id)
        except ValueError as e:
            messagebox.showerror("削除できません", str(e), parent=self)
            return
        self.clear()
        self.refresh()


# ============================================================
# 授業
# ============================================================

def period_choices():
    """時限のプルダウン：{"1限 (09:00〜10:30)": 1, …}"""
    return {f"{p['period_no']}限 ({p['start_time']}〜{p['end_time']})": p["period_no"]
            for p in db.get_periods()}


def course_label(c):
    """授業を「統計学（後期 月3限）」の形の文字にする。同じ名前の授業を見分けるため。"""
    sem = {1: "前期", 2: "後期"}.get(c["semester"], "")
    return f"{c['name']}（{sem} {config.WEEKDAY_LABELS[c['weekday']]}{c['period_no']}限）"


def course_editor(parent):
    # 今が前期なら「前期」、それ以外は「後期」を最初に入れておく
    sem_default = "前期" if schedule.semester_of(date.today()) == 1 else "後期"
    fields = [
        Field("name", "科目名", required=True, width=24),
        Field("semester", "学期", "choice", required=True, default=sem_default, choices=SEMESTERS),
        Field("weekday", "曜日", "choice", required=True, default="月", choices=WEEKDAYS),
        Field("period_no", "時限", "choice", required=True, choices=period_choices),
        Field("room", "教室"),
        Field("teacher", "教員"),
        Field("absence_limit", "欠席の上限(回)", "int", required=True, default="5", low=0),
        Field("lates_per_absence", "遅刻◯回で欠席1回", "int", required=True, default="3", low=0),
        Field("memo", "メモ", width=24),
    ]
    columns = [
        ("学期", lambda c: {1: "前期", 2: "後期"}.get(c["semester"], ""), 50),
        ("曜日・時限", lambda c: f"{config.WEEKDAY_LABELS[c['weekday']]}{c['period_no']}限", 80),
        ("科目名", lambda c: c["name"], 200),
        ("教室", lambda c: c["room"] or "", 80),
        ("教員", lambda c: c["teacher"] or "", 100),
        ("欠席上限", lambda c: f"{c['absence_limit']}回", 70),
        ("遅刻換算", lambda c: f"{c['lates_per_absence']}回で欠席1" if c["lates_per_absence"] else "なし", 90),
        ("メモ", lambda c: c["memo"] or "", 160),
    ]
    return RecordEditor(
        parent, columns, fields,
        load=db.get_courses,
        add=lambda v: db.add_course(**v),   # **v：dict を「名前=値」の引数に展開する
        update=lambda i, v: db.update_course(i, **v),
        delete=db.delete_course,
        name_of=course_label,
        note="週に2回ある科目は、曜日ごとに1件ずつ登録してください。"
             "「遅刻◯回で欠席1回」を 0 にすると、遅刻を欠席に換算しません。",
        delete_note="この授業の出欠・休講・補講の記録も一緒に消えます。",
    )


# ============================================================
# 休講・補講
# ============================================================

CHANGE_KINDS = {"休講": "cancel", "補講": "makeup"}


def load_changes():
    """休講・補講の一覧に、授業の dict を "course" としてくっつけて返す。"""
    courses = {c["id"]: c for c in db.get_courses()}
    return [dict(ch, course=courses.get(ch["course_id"])) for ch in db.get_course_changes()]


def add_change(v):
    """休講・補講を登録する。休講の日がその授業の曜日でなければエラーにする。"""
    course = db.get_course(v["course_id"])
    d = parse_date(v["date"])
    if v["kind"] == "cancel":
        if d.weekday() != course["weekday"]:
            raise ValueError(f"{v['date']} は{config.WEEKDAY_LABELS[d.weekday()]}曜日なので、"
                             f"この授業（{config.WEEKDAY_LABELS[course['weekday']]}曜日）の日ではありません")
        v["period_no"] = None   # 休講に時限はいらない
    db.add_course_change(v["course_id"], v["date"], v["kind"], v["period_no"])


def change_editor(parent):
    fields = [
        Field("course_id", "授業", "choice", required=True, width=36,
              choices=lambda: {course_label(c): c["id"] for c in db.get_courses()}),
        Field("kind", "種類", "choice", required=True, default="休講", choices=CHANGE_KINDS),
        Field("date", "日付", "date", required=True, default=date.today().isoformat()),
        Field("period_no", "補講の時限", "choice", choices=period_choices),
    ]

    def day(ch):
        d = parse_date(ch["date"])
        return f"{ch['date']}({config.WEEKDAY_LABELS[d.weekday()]})"

    columns = [
        ("日付", day, 120),
        ("種類", lambda ch: "休講" if ch["kind"] == "cancel" else "補講", 60),
        ("授業", lambda ch: course_label(ch["course"]) if ch["course"] else "", 300),
        ("時限", lambda ch: f"{ch['period_no']}限" if ch["period_no"] else "", 60),
    ]
    return RecordEditor(
        parent, columns, fields,
        load=load_changes, add=add_change, update=None,
        delete=db.delete_course_change,
        name_of=lambda ch: f"{ch['date']} の{'休講' if ch['kind'] == 'cancel' else '補講'}",
        note="補講の時限を空にすると、いつもの時限になります。休講の回は出欠の記録の対象から外れます。",
    )


# ============================================================
# バイト先
# ============================================================

def save_job(job_id, v):
    """バイト先を追加（job_id が None）または変更する。

    「メイン」にしたバイト先があれば、ほかのバイト先のメインは外す（メインは1つだけ）。
    """
    if job_id is None:
        job_id = db.add_job(**v)
    else:
        db.update_job(job_id, **v)
    if v["is_main"]:
        for j in db.get_jobs():
            if j["id"] != job_id and j["is_main"]:
                db.update_job(j["id"], is_main=0)


def delete_job(job_id):
    try:
        db.delete_job(job_id)
    except sqlite3.IntegrityError:
        # events.job_id がこのバイト先を参照しているため、データベースが削除を断った
        raise ValueError("このバイト先のシフトが登録されているので削除できません。\n"
                         "先にカレンダーからシフトを削除してください。") from None


def job_editor(parent):
    fields = [
        Field("name", "名前", required=True),
        Field("hourly_wage", "時給(円)", "int", required=True, low=1),
        Field("night_rate", "深夜割増(%)", "percent", required=True, default="25", low=0),
        Field("transport_per_day", "交通費(円/日)", "int", required=True, default="0", low=0),
        Field("is_main", "メインのバイト先", "check", default=False),
    ]
    columns = [
        ("名前", lambda j: ("★ " if j["is_main"] else "") + j["name"], 200),
        ("時給", lambda j: f"{j['hourly_wage']:,}円", 80),
        ("深夜割増", lambda j: f"{round(j['night_rate'] * 100)}%", 80),
        ("交通費/日", lambda j: f"{j['transport_per_day']:,}円", 80),
    ]
    return RecordEditor(
        parent, columns, fields,
        load=db.get_jobs,
        add=lambda v: save_job(None, v),
        update=save_job,
        delete=delete_job,
        name_of=lambda j: j["name"],
        note="★ がメインのバイト先です。扶養ラインまで「あと何時間」や、支出の時給換算に使います。",
    )


# ============================================================
# 固定費
# ============================================================

def add_fixed_cost(v):
    """固定費を追加して、支払日を過ぎていれば今月の分をすぐ家計簿に記録する。"""
    fixed_id = db.add_fixed_cost(v["name"], v["amount"], v["day_of_month"], v["category"])
    if not v["active"]:
        db.update_fixed_cost(fixed_id, active=0)
    db.apply_fixed_costs(date.today())


def update_fixed_cost(fixed_id, v):
    db.update_fixed_cost(fixed_id, **v)
    db.apply_fixed_costs(date.today())


def fixed_cost_editor(parent):
    fields = [
        Field("name", "名前", required=True),
        Field("amount", "金額(円)", "int", required=True, low=1),
        Field("day_of_month", "支払日(日)", "int", required=True, default="1", low=1, high=31),
        Field("category", "カテゴリ", "choice", required=True, default="固定費",
              choices={c: c for c in config.EXPENSE_CATEGORIES}),
        Field("active", "有効（払っている）", "check", default=True),
    ]
    columns = [
        ("名前", lambda f: f["name"], 180),
        ("金額", lambda f: f"{f['amount']:,}円", 90),
        ("支払日", lambda f: "毎月末" if f["day_of_month"] >= 31 else f"毎月{f['day_of_month']}日", 90),
        ("カテゴリ", lambda f: f["category"], 80),
        ("状態", lambda f: "有効" if f["active"] else "停止中", 70),
    ]
    return RecordEditor(
        parent, columns, fields,
        load=lambda: db.get_fixed_costs(active_only=False),
        add=add_fixed_cost,
        update=update_fixed_cost,
        delete=db.delete_fixed_cost,
        name_of=lambda f: f["name"],
        note="支払日を過ぎると、その月の分が家計簿に自動で記録されます（31日にすると月末）。\n"
             "解約したときは「有効」のチェックを外して変更すると、これまでの記録を残したまま止められます。",
        delete_note="家計簿に記録済みの支払いは消えません。",
    )


# ============================================================
# 基本（学期・お金）
# ============================================================

BASIC_FIELDS = [
    Field("semester1_start", "前期の開始日", "date", required=True, width=14),
    Field("semester1_end", "前期の終了日", "date", required=True, width=14),
    Field("semester2_start", "後期の開始日", "date", required=True, width=14),
    Field("semester2_end", "後期の終了日", "date", required=True, width=14),
    Field("monthly_budget", "月の予算(円)", "int", required=True, low=0, width=14),
    Field("tuition_per_year", "年間学費(円)", "int", required=True, low=0, width=14),
    Field("fuyo_limit", "扶養ライン(円)", "int", required=True, low=0, width=14,
          suggest=["1230000", "1300000", "1500000"]),
    Field("weekly_work_limit", "週の勤務上限(時間)", "int", required=True, low=1, width=14),
]


class BasicPage(ttk.Frame):
    """学期の期間とお金の設定。"""

    def __init__(self, parent):
        super().__init__(parent, padding=20)
        semester = ttk.LabelFrame(self, text="学期", padding=10)
        semester.pack(fill="x")
        self.vars = make_form(semester, BASIC_FIELDS[:4])

        money = ttk.LabelFrame(self, text="お金・バイト", padding=10)
        money.pack(fill="x", pady=10)
        self.vars.update(make_form(money, BASIC_FIELDS[4:]))   # update：dict に追加する

        ttk.Label(self, foreground="#666666", justify="left", text=(
            "・年間学費は「1コマの値段」の計算に使います。\n"
            "・扶養ライン：123万円＝親の扶養控除の目安、130万円・150万円（19〜22歳）＝社会保険の扶養の目安。\n"
            "　目安です。最新の制度を確認してください。\n"
            "・週の勤務上限は「このシフト入れて大丈夫？」の判定に使います。"
        )).pack(anchor="w")
        ttk.Button(self, text="保存", command=self.save).pack(anchor="w", pady=10)
        self.load()

    def load(self):
        for f in BASIC_FIELDS:
            self.vars[f.key].set(db.get_setting(f.key, ""))

    def save(self):
        try:
            values = {f.key: f.read(self.vars[f.key].get()) for f in BASIC_FIELDS}
            for sem, name in ((1, "前期"), (2, "後期")):
                # "2026-04-06" 形式の文字列は、そのまま大小比較すると日付の前後になる
                if values[f"semester{sem}_start"] > values[f"semester{sem}_end"]:
                    raise ValueError(f"{name}の開始日が終了日より後になっています")
        except ValueError as e:
            show_error(self, e)
            return
        for key, value in values.items():
            db.set_setting(key, value)
        messagebox.showinfo("保存", "設定を保存しました", parent=self)


# ============================================================
# 時限
# ============================================================

class PeriodPage(ttk.Frame):
    """時限ごとの開始・終了時刻の設定。"""

    def __init__(self, parent):
        super().__init__(parent, padding=20)
        self.table = ttk.Frame(self)
        self.table.pack(anchor="w")
        buttons = ttk.Frame(self)
        buttons.pack(anchor="w", pady=10)
        ttk.Button(buttons, text="保存", command=self.save).pack(side="left")
        ttk.Button(buttons, text="時限を1つ増やす", command=self.add_row).pack(side="left", padx=6)
        ttk.Label(self, text="時刻は 9:00 の形で入力します。授業の時刻は、ここを変えると全部の回に反映されます。",
                  foreground="#666666").pack(anchor="w")
        self.rows = []   # [(時限, 開始の変数, 終了の変数), …]
        self.load()

    def load(self):
        for w in self.table.winfo_children():
            w.destroy()
        self.rows = []
        ttk.Label(self.table, text="開始").grid(row=0, column=1)
        ttk.Label(self.table, text="終了").grid(row=0, column=3)
        for p in db.get_periods():
            self.add_row(p["start_time"], p["end_time"])

    def add_row(self, start="", end=""):
        """表に1行（1つの時限）を足す。"""
        no = len(self.rows) + 1
        r = no   # 0行目は見出しなので、n限は n行目
        start_var, end_var = tk.StringVar(value=start), tk.StringVar(value=end)
        ttk.Label(self.table, text=f"{no}限").grid(row=r, column=0, padx=(0, 10), pady=3)
        ttk.Entry(self.table, textvariable=start_var, width=8).grid(row=r, column=1)
        ttk.Label(self.table, text="〜").grid(row=r, column=2, padx=4)
        ttk.Entry(self.table, textvariable=end_var, width=8).grid(row=r, column=3)
        self.rows.append((no, start_var, end_var))

    def save(self):
        periods = []
        try:
            for no, start_var, end_var in self.rows:
                if not start_var.get().strip() and not end_var.get().strip():
                    continue   # 両方空の行（増やしたけど使わない行）は保存しない
                start = check_time(start_var.get(), f"{no}限の開始")
                end = check_time(end_var.get(), f"{no}限の終了")
                if start >= end:
                    raise ValueError(f"{no}限の終了が開始より前になっています")
                periods.append((no, start, end))
        except ValueError as e:
            show_error(self, e)
            return
        for p in periods:
            db.set_period(*p)
        self.load()
        messagebox.showinfo("保存", "時限の時刻を保存しました", parent=self)
