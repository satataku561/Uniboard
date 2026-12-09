"""
attendance_tab.py ― 出欠タブ（担当C）

【画面の構成】
  上段：日付の切り替え（◀ 今日 ▶）と、1コマの値段・学期のサボり合計（独自機能2）
  中段：その日の授業。ボタン1つで 出席／欠席／遅刻／公欠 を記録できる
  下段：単位が危ない順の一覧（残り2回で黄・1回で赤・上限で黒）
        行をダブルクリックすると、その授業の出欠の履歴を開いて、記録し忘れた回もまとめて直せる

【計算はしない】
  残り回数や危険度の計算は attendance.py、データの保存は db.py の関数を呼ぶだけにしている。
"""

import array
import io
import sys
import threading
import tkinter as tk
import wave
from datetime import date, timedelta
from tkinter import ttk

import attendance
import config
import db
import schedule
from timeutil import parse_date

# 学期のプルダウン：表示名 → attendance.risk_ranking() に渡す値
SEMESTER_CHOICES = {"すべて": None, "前期": 1, "後期": 2}
SEMESTER_SHORT = {1: "前", 2: "後"}

# 欠席・遅刻のときに鳴らす音。実質欠席が DANGER_ABSENCES 回以上なら DANGER_WAV
WARNING_WAV = r"C:\Windows\Media\Windows Hardware Fail.wav"
DANGER_WAV = r"C:\Windows\Media\Windows Critical Stop.wav"
DANGER_ABSENCES = 3

# 記録したボタンの色
STATUS_COLORS = {"present": "#5CB85C", "absent": "#E74C3C", "late": "#F0AD4E", "excused": "#4A90D9"}

# 一覧の列：(列の名前, 見出し, 幅)
RANK_COLUMNS = [
    ("name", "科目", 220), ("slot", "曜日・時限", 90),
    ("present", "出席", 50), ("absent", "欠席", 50), ("late", "遅刻", 50),
    ("excused", "公欠", 50), ("effective", "実質欠席", 70),
    ("limit", "上限", 50), ("remaining", "あと休める", 90),
]


def build(parent):
    """main.py から呼ばれる。出欠タブの画面を作って返す。"""
    return AttendanceTab(parent)


def day_text(d):
    """date を "12/9(水)" の形の文字列にする。"""
    return f"{d.month}/{d.day}({config.WEEKDAY_LABELS[d.weekday()]})"


def remaining_text(remaining):
    """あと何回休めるかの表示。マイナスなら「超過」と出す。"""
    if remaining < 0:
        return f"{remaining}（超過）"
    return f"{remaining}回"


def setup_risk_colors(tree):
    """Treeview の行の色（タグ）を危険度ごとに用意する。

    tree.insert(..., tags=("red",)) のようにタグをつけると、その行がこの色になる。
    黒の行は文字が見えなくなるので、文字を白にする。
    """
    for level, color in config.RISK_COLORS.items():
        tree.tag_configure(level, background=color,
                           foreground="white" if level == "black" else "black")


class AttendanceTab(ttk.Frame):
    """出欠タブの画面。ttk.Frame を継承しているので、そのまま notebook に追加できる。"""

    def __init__(self, parent):
        super().__init__(parent, padding=10)
        self.day = date.today()          # 中段に表示している日
        self.message = tk.StringVar()    # 記録したときのメッセージ

        # ---------- 上段：日付の切り替え ----------
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Button(top, text="◀", width=3, command=lambda: self.move_day(-1)).pack(side="left")
        self.day_label = ttk.Label(top, width=11, anchor="center", font=(config.FONT_FAMILY, 15, "bold"))
        self.day_label.pack(side="left")
        ttk.Button(top, text="▶", width=3, command=lambda: self.move_day(1)).pack(side="left")
        ttk.Button(top, text="今日", command=self.go_today).pack(side="left", padx=8)

        # ---------- 中段：サボった金額と、その日の授業 ----------
        # 上下に空きの Frame を置いて（expand=True で余った高さを分け合う）、画面の真ん中あたりに出す
        ttk.Frame(self).pack(fill="both", expand=True)
        self.money_label = ttk.Label(self, font=(config.FONT_FAMILY, 16, "bold"))
        self.money_label.pack(pady=(0, 8))
        self.day_box = ttk.LabelFrame(self, text="この日の授業", padding=10)
        self.day_box.pack(fill="x", pady=(0, 4))
        ttk.Label(self, textvariable=self.message, foreground="#C0392B",
                  font=(config.FONT_FAMILY, 12)).pack(anchor="w")
        ttk.Frame(self).pack(fill="both", expand=True)

        # ---------- 下段：単位が危ない順 ----------
        rank_box = ttk.LabelFrame(self, text="単位が危ない順", padding=10)
        rank_box.pack(fill="x")

        bar = ttk.Frame(rank_box)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="学期").pack(side="left")
        self.semester = ttk.Combobox(bar, values=list(SEMESTER_CHOICES), state="readonly", width=6)
        self.semester.pack(side="left", padx=5)
        # 今が前期なら前期、後期なら後期、休み中なら「すべて」を最初に選んでおく
        current = schedule.semester_of(date.today())
        self.semester.set({1: "前期", 2: "後期"}.get(current, "すべて"))
        self.semester.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Label(bar, text="行をダブルクリック → 出欠の履歴（記録し忘れた回もここで直せます）",
                  foreground="#555555").pack(side="right")

        self.tree = ttk.Treeview(rank_box, columns=[c[0] for c in RANK_COLUMNS],
                                 show="headings", selectmode="browse", height=7)
        for key, heading, width in RANK_COLUMNS:
            self.tree.heading(key, text=heading)
            # 科目名だけ左寄せ、数字は中央寄せ
            self.tree.column(key, width=width, anchor="w" if key == "name" else "center")
        setup_risk_colors(self.tree)
        scroll = ttk.Scrollbar(rank_box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.open_history)

        # <Map> は「画面に表示されたとき」のイベント。
        # 出欠タブを開くたびに最新の状態にする（設定タブで授業を足したときなどのため）
        self.bind("<Map>", lambda e: self.refresh())
        self.refresh()

    # ============================================================
    # 表示の更新
    # ============================================================

    def refresh(self):
        """画面全体を最新のデータで作り直す。"""
        self.refresh_day()
        self.refresh_ranking()
        self.refresh_money()

    def refresh_day(self):
        """中段（その日の授業と記録ボタン）を作り直す。"""
        box = self.day_box
        for w in box.winfo_children():   # いったん全部消してから作り直す
            w.destroy()
        self.day_label.config(text=day_text(self.day))
        box.config(text="今日の授業" if self.day == date.today() else "この日の授業")

        sessions = attendance.sessions_on(self.day)
        if not sessions:
            ttk.Label(box, text="この日の授業はありません").grid(row=0, column=0, sticky="w")
            return

        future = self.day > date.today()
        for row, s in enumerate(sessions):
            name = s["name"] + ("（補講）" if s["makeup"] else "")
            if s["room"]:
                name += f"  {s['room']}"
            ttk.Label(box, text=f"{s['period_no']}限").grid(row=row, column=0, sticky="w")
            ttk.Label(box, text=name, width=34).grid(row=row, column=1, sticky="w", padx=8)

            if s["cancelled"]:
                ttk.Label(box, text="休講", foreground="#666666").grid(row=row, column=2, sticky="w")
                continue

            # 今の記録（未記録ならグレー）
            label = config.ATTENDANCE_LABELS.get(s["status"], "未記録")
            ttk.Label(box, text=label, width=6, font=(config.FONT_FAMILY, 11, "bold"),
                      foreground="#666666" if s["status"] is None else "black"
                      ).grid(row=row, column=2, sticky="w")

            # 記録ボタン。lambda の s=s, st=status は「今のループの値」を覚えさせるための書き方
            # （これがないと、全部のボタンが最後の授業の値を使ってしまう）
            state = "disabled" if future else "normal"
            # 今の記録のボタンだけ色をつける（ttk.Button は色を変えられないので tk.Button）
            for i, (status, text) in enumerate(config.ATTENDANCE_LABELS.items()):
                btn = tk.Button(box, text=text, width=6, state=state,
                                command=lambda s=s, st=status: self.record(s, st))
                if status == s["status"]:
                    btn.config(bg=STATUS_COLORS[status], fg="white", relief="sunken")
                btn.grid(row=row, column=3 + i, padx=2, pady=2)
            tk.Button(box, text="取消", width=6,
                      state="normal" if s["status"] else "disabled",
                      command=lambda s=s: self.record(s, None)
                      ).grid(row=row, column=7, padx=(10, 0))

        if future:
            ttk.Label(box, text="※ 先の日の出欠はまだ記録できません", foreground="#666666"
                      ).grid(row=len(sessions), column=0, columnspan=8, sticky="w", pady=(6, 0))

    def refresh_ranking(self):
        """下段の「単位が危ない順」の一覧を作り直す。"""
        self.tree.delete(*self.tree.get_children())   # 全部の行を消す
        sem = SEMESTER_CHOICES[self.semester.get()]
        for st in attendance.risk_ranking(sem):
            c = st["course"]
            slot = f"{config.WEEKDAY_LABELS[c['weekday']]}{c['period_no']}限"
            if sem is None:   # 「すべて」のときは前期／後期もわかるようにする
                slot = SEMESTER_SHORT.get(c["semester"], "") + " " + slot
            n = st["counts"]
            values = (c["name"], slot, n["present"], n["absent"], n["late"], n["excused"],
                      st["effective_absences"], c["absence_limit"], remaining_text(st["remaining"]))
            # iid に授業の id を入れておくと、ダブルクリックした行がどの授業かわかる
            self.tree.insert("", "end", iid=str(c["id"]), values=values, tags=(st["level"],))

    def refresh_money(self):
        """上段の「1コマの値段」「サボり合計」を更新する。"""
        price = attendance.class_price()
        if price is None:
            self.money_label.config(text="設定タブで学費と授業を登録すると、1コマの値段が出ます")
            return
        label = self.semester.get()
        sem = SEMESTER_CHOICES[label]
        cost = attendance.absence_cost(sem)
        title = "全学期" if sem is None else label
        self.money_label.config(text=f"1コマの値段  約{price:,}円　｜　{title}のサボり合計  {cost:,}円")

    # ============================================================
    # ボタンの処理
    # ============================================================

    def move_day(self, days):
        """表示する日を days 日ずらす（◀ は -1、▶ は +1）。"""
        self.day += timedelta(days=days)
        self.message.set("")
        self.refresh_day()

    def go_today(self):
        self.day = date.today()
        self.message.set("")
        self.refresh_day()

    def record(self, session, status):
        """出欠を記録する。status が None なら記録を取り消す。"""
        course_id, d = session["course_id"], session["date"]
        if status is None:
            db.delete_attendance(course_id, d)
            self.message.set(f"{session['name']}：記録を取り消しました")
        else:
            db.set_attendance(course_id, d, status)
            self.message.set(record_message(session["name"], course_id, status))
            if status in ("absent", "late"):
                self.warning_sound(course_id)
        self.refresh()

    def warning_sound(self, course_id):
        """警告音を鳴らす。実質欠席が3回以上なら、もっと深刻な音にする。

        Windows 以外はふつうのビープ音。
        """
        if sys.platform == "win32":
            st = attendance.course_status(db.get_course(course_id))
            wav = DANGER_WAV if st["effective_absences"] >= DANGER_ABSENCES else WARNING_WAV
            # 鳴っている間に画面が止まらないように、別のスレッドで鳴らす
            threading.Thread(target=play_loud, args=(wav,), daemon=True).start()
        else:
            self.bell()

    def open_history(self, event):
        """一覧の行をダブルクリックしたとき：その授業の履歴ウィンドウを開く。"""
        item = self.tree.identify_row(event.y)   # クリックした位置の行
        if not item:
            return   # 見出しや空白をクリックしたとき
        course = db.get_course(int(item))
        if course:
            HistoryWindow(self, course, on_change=self.refresh)


def play_loud(path):
    """wav ファイルを、音割れしない範囲でいちばん大きくして鳴らす（Windows のみ）。

    元の音は小さめなので、波の大きさ（サンプルの値）を何倍かにしてから鳴らす。
    """
    import winsound
    with wave.open(path) as w:
        params = w.getparams()
        samples = array.array("h", w.readframes(w.getnframes()))   # 16bit の数の並び
    gain = 32000 / max(abs(x) for x in samples)   # 16bit の最大は 32767
    louder = array.array("h", (int(x * gain) for x in samples))

    buf = io.BytesIO()   # ファイルに保存せず、メモリの上で wav を作る
    with wave.open(buf, "wb") as w:
        w.setparams(params)
        w.writeframes(louder.tobytes())
    winsound.PlaySound(buf.getvalue(), winsound.SND_MEMORY)


def record_message(name, course_id, status):
    """記録したあとに出すメッセージを作る。

    欠席なら1コマの値段（独自機能2）、危なくなっていれば残り回数も添える。
    """
    text = f"{name}：{config.ATTENDANCE_LABELS[status]}で記録しました"
    if status == "absent":
        price = attendance.class_price()
        if price:
            text += f"。このサボりは約{price:,}円分です"
    st = attendance.course_status(db.get_course(course_id))
    if st["remaining"] < 0:
        text += f"　⚫ 欠席の上限を{-st['remaining']}回超えています"
    elif st["remaining"] == 0:
        text += "　⚫ 欠席の上限に達しました（もう休めません）"
    elif st["level"] != "ok":
        text += f"　⚠ あと{st['remaining']}回しか休めません"
    return text


# ============================================================
# 出欠の履歴ウィンドウ
# ============================================================

class HistoryWindow(tk.Toplevel):
    """1つの授業の、学期の初日から今日までの回ごとの出欠を表示・修正するウィンドウ。

    行を選んで（Ctrl / Shift で複数選択もできる）ボタンを押すと、まとめて記録できる。
    on_change には、記録を変えたときに呼ぶ関数（出欠タブの再表示）を渡す。
    """

    def __init__(self, parent, course, on_change):
        super().__init__(parent)
        self.course = course
        self.on_change = on_change
        self.title(f"出欠の履歴：{course['name']}")
        self.geometry("460x520")
        self.transient(parent)   # 親ウィンドウの手前に出す

        info = (f"{course['name']}　{config.WEEKDAY_LABELS[course['weekday']]}{course['period_no']}限"
                f"　欠席上限 {course['absence_limit']}回")
        if course["lates_per_absence"]:
            info += f"　遅刻{course['lates_per_absence']}回で欠席1回"
        ttk.Label(self, text=info, padding=(10, 10, 10, 0)).pack(anchor="w")
        self.summary = ttk.Label(self, padding=(10, 4), font=(config.FONT_FAMILY, 11, "bold"))
        self.summary.pack(anchor="w")

        frame = ttk.Frame(self, padding=(10, 0))
        frame.pack(fill="both", expand=True)
        # selectmode="extended" で複数行を選べるようにする
        self.tree = ttk.Treeview(frame, columns=("date", "status"), show="headings",
                                 selectmode="extended")
        self.tree.heading("date", text="日付")
        self.tree.heading("status", text="出欠")
        self.tree.column("date", width=160, anchor="center")
        self.tree.column("status", width=120, anchor="center")
        self.tree.tag_configure("none", foreground="#C0392B")   # 未記録は赤い文字
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        buttons = ttk.Frame(self, padding=10)
        buttons.pack(fill="x")
        ttk.Label(buttons, text="選んだ回を：").pack(side="left")
        for status, text in config.ATTENDANCE_LABELS.items():
            ttk.Button(buttons, text=text, width=5,
                       command=lambda st=status: self.set_selected(st)).pack(side="left", padx=2)
        ttk.Button(buttons, text="取消", width=5,
                   command=lambda: self.set_selected(None)).pack(side="left", padx=(8, 0))

        self.load()

    def load(self):
        """履歴を読み直して表に出す。"""
        self.tree.delete(*self.tree.get_children())
        history = attendance.course_history(self.course, date.today())
        for h in history:
            label = config.ATTENDANCE_LABELS.get(h["status"], "未記録")
            self.tree.insert("", "end", iid=h["date"], values=(day_text(parse_date(h["date"])), label),
                             tags=("none",) if h["status"] is None else ())

        st = attendance.course_status(self.course)
        unrecorded = sum(1 for h in history if h["status"] is None)
        text = f"実質の欠席 {st['effective_absences']}回　あと休める {remaining_text(st['remaining'])}"
        if unrecorded:
            text += f"　（未記録 {unrecorded}回）"
        self.summary.config(text=text)

    def set_selected(self, status):
        """選んだ行（日付）すべてに出欠を記録する。status が None なら取り消す。"""
        dates = self.tree.selection()   # 選ばれている行の iid（＝日付）のタプル
        if not dates:
            return
        for d in dates:
            if status is None:
                db.delete_attendance(self.course["id"], d)
            else:
                db.set_attendance(self.course["id"], d, status)
        self.load()
        self.tree.selection_set(dates)   # 選んでいた行をそのまま選んだ状態に戻す
        self.on_change()
