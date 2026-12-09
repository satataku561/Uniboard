"""
main.py ― アプリの起動ファイル（担当C）

【このファイルの役割】
  1. データベースの準備（表を作る・固定費を記録する）
  2. ウィンドウとタブ（カレンダー／家計簿／出欠／設定）を作る
  3. 起動したときに「今日のまとめ」を表示する

【実行のしかた】
    python main.py

【タブの作り方（各担当の人へ）】
  calendar_tab.py などのファイルに build(parent) という関数を作り、
  ttk.Frame を作って返してください。ファイルを置くだけで、このファイルが自動で読み込みます。
  ファイルがまだないうちは「作成中」と表示されます。

    # 例: calendar_tab.py
    from tkinter import ttk

    def build(parent):
        frame = ttk.Frame(parent)
        ttk.Label(frame, text="カレンダー").pack()
        return frame
"""

import ctypes
import importlib
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import date
from tkinter import ttk

import attendance
import config
import db
import salary
import schedule
from timeutil import month_range

# タブの一覧：(タブに表示する名前, ファイル名(.pyなし), 担当)
# 並び順のとおりに左からタブが並ぶ。
TABS = [
    ("カレンダー", "calendar_tab", "A"),
    ("家計簿", "money_tab", "B"),
    ("出欠", "attendance_tab", "C"),
    ("設定", "settings_tab", "C"),
]


def build_tab(notebook, title, module_name, owner):
    """タブを1つ作って notebook（タブの入れ物）に追加する。

    importlib.import_module("calendar_tab") は import calendar_tab と同じ意味だが、
    ファイル名を文字列で指定できるので、TABS のリストからまとめて読み込める。
    """
    try:
        module = importlib.import_module(module_name)
        frame = module.build(notebook)
    except ModuleNotFoundError as e:
        # ファイルがまだない → 「作成中」の仮の画面を出す
        # ただし、タブのファイルの中で import に失敗した場合はちゃんとエラーにする
        # （e.name が見つからなかったモジュールの名前）
        if e.name != module_name:
            raise
        frame = ttk.Frame(notebook, padding=40)
        ttk.Label(frame, text=f"{title}（担当{owner}・{module_name}.py 作成中）",
                  font=(config.FONT_FAMILY, 14)).pack()
    notebook.add(frame, text=title)


# ============================================================
# 今日のまとめ
# ============================================================

def remaining_budget(today):
    """今月の「残り使える額」を計算する（構想書 §4-5）。

    残り使える額 ＝ 月の予算 − 今月の支出 − 今日以降の予定の予算（まだ記録していないもの）

    「予定の予算」は飲み会代などの支出見込み。
    すでに「支出として記録」した予定は、支出の方に入っているので二重に引かない。
    """
    first, last = month_range(today.year, today.month)
    # 今月の支出の合計
    spent = sum(t["amount"] for t in
                db.get_transactions(first.isoformat(), last.isoformat(), "expense"))
    # 支出として記録済みの予定の id を集める（set 内包表記）
    recorded = {t["event_id"] for t in
                db.get_transactions(first.isoformat(), last.isoformat()) if t["event_id"]}
    # 今日〜月末の予定の予算のうち、まだ記録していない分の合計
    planned = sum(ev["budget"] or 0 for ev in
                  db.get_events(today.isoformat(), last.isoformat())
                  if ev["id"] not in recorded)
    return db.get_int_setting("monthly_budget") - spent - planned


def today_summary_text(today):
    """「今日のまとめ」に表示する文章を作って返す。

    画面を作る部分と文章を作る部分を分けているので、
    画面を出さずに print(today_summary_text(date.today())) で中身を確認できる。
    """
    # lines に1行ずつ追加していき、最後に改行でつなげる
    lines = [f"■ 今日の予定  {today.month}/{today.day}({config.WEEKDAY_LABELS[today.weekday()]})"]

    # 授業ごとの出欠の状況を {授業id: 状況} にしておく（危ない授業に印をつけるため）
    risk = {s["course"]["id"]: s for s in attendance.risk_ranking()}
    jobs = {j["id"]: j for j in db.get_jobs()}

    # --- 今日の予定 ---
    items = schedule.items_for_range(today, today)
    if not items:
        lines.append("   予定はありません")
    for it in items:
        text = f"  {it['start_time']}  "
        if it["kind"] == config.KIND_CLASS:
            # 授業：時限・科目名・教室、休講なら【休講】、危なければ残り回数
            text += f"{it['period_no']}限 {it['name']}"
            if it["room"]:
                text += f" ({it['room']})"
            if it["cancelled"]:
                text += " 【休講】"
            st = risk.get(it["course_id"])
            if st and st["level"] != "ok":
                text += f"  ⚠残り{max(st['remaining'], 0)}回"
        else:
            # 予定：件名と時間、バイトなら給料
            text += f"{it['title']} {it['start_time']}-{it['end_time']}"
            if it["kind"] == config.KIND_JOB and it["job_id"] in jobs:
                pay = salary.calc_shift_pay(it, jobs[it["job_id"]])
                text += f"  +{pay['total']:,}円"   # :, は「3桁ごとにカンマ」
        lines.append(text)

    # --- お金 ---
    lines.append("")
    lines.append(f"■ 今月の残り使える額  {remaining_budget(today):,}円")
    lines.append(f"   今月のバイト代(見込み)  {salary.monthly_pay(today.year, today.month):,}円")
    fuyo = salary.fuyo_status(today.year)
    if fuyo["remaining"] >= 0:
        # :.0f は「小数点以下0桁で表示」
        lines.append(f"   扶養ラインまで  あと{fuyo['remaining']:,}円（約{fuyo['hours_left']:.0f}時間）")
    else:
        lines.append(f"   ⚠ 扶養ラインを {-fuyo['remaining']:,}円 超えています")

    # --- 単位が危ない授業 ---
    lines.append("")
    lines.append("■ 単位が危ない授業")
    marks = {"yellow": "🟡", "red": "🔴", "black": "⚫"}
    danger = [s for s in attendance.risk_ranking() if s["level"] != "ok"]
    if not danger:
        lines.append("   なし")
    for s in danger:
        lines.append(f"   {s['course']['name']}  残り{max(s['remaining'], 0)}回 {marks[s['level']]}")

    return "\n".join(lines)


def show_today_summary(root, today):
    """「今日のまとめ」を小さなウィンドウで表示する。"""
    win = tk.Toplevel(root)   # Toplevel：メインとは別のウィンドウ
    win.title("今日のまとめ")
    win.transient(root)       # メインウィンドウの手前に表示する
    ttk.Label(win, text=today_summary_text(today), justify="left",
              font=(config.FONT_FAMILY, 12), padding=20).pack()
    ttk.Button(win, text="閉じる", command=win.destroy).pack(pady=(0, 15))
    # 画面の真ん中に出す（中身の大きさが決まってから位置を計算する）
    win.update_idletasks()
    x = (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2
    y = (win.winfo_screenheight() - win.winfo_reqheight()) // 2
    win.geometry(f"+{x}+{y}")
    win.grab_set()            # 閉じるまでメインウィンドウを操作できないようにする


def setup_fonts(root):
    """標準の文字を大きくする。font= を指定していない部品はまとめて変わる。"""
    for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont"):
        tkfont.nametofont(name).configure(family=config.FONT_FAMILY, size=config.FONT_SIZE)
    # 表は行の高さが固定なので、文字が大きくなった分だけ広げる
    height = tkfont.nametofont("TkDefaultFont").metrics("linespace") + 8
    style = ttk.Style(root)
    style.configure("Treeview", rowheight=height)
    style.configure("TNotebook.Tab", padding=(12, 4))


def main():
    """アプリを起動する。"""
    db.init_db()               # 表がなければ作る
    today = date.today()
    db.apply_fixed_costs(today)   # 今月の固定費を記録（記録済みなら何もしない）

    # 画面の拡大率が 150% などのとき、文字がぼやけないようにする（Windows のみ）
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    root = tk.Tk()             # メインウィンドウ
    root.title(config.APP_NAME)
    setup_fonts(root)
    # 幅x高さ+左上の位置（ピクセル）。拡大率に合わせて広げる（100% のとき 96）
    scale = root.winfo_fpixels("1i") / 96
    root.geometry(f"{int(1000 * scale)}x{int(650 * scale)}+40+20")

    notebook = ttk.Notebook(root)   # Notebook：タブ切り替えの部品
    notebook.pack(fill="both", expand=True)
    for title, module_name, owner in TABS:
        build_tab(notebook, title, module_name, owner)

    # メインウィンドウが表示されてから「今日のまとめ」を出す（200ミリ秒後）
    root.after(200, lambda: show_today_summary(root, today))
    root.mainloop()            # ウィンドウを閉じるまでここで待ち続ける


# このファイルを直接実行したときだけ main() を呼ぶ。
# ほかのファイルから import main したときには起動しない（テストなどで便利）。
if __name__ == "__main__":
    main()
