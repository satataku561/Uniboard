# UniBoard

予定を入れるだけで、お金と単位が見える大学生向けアプリ。設計は [UniBoard構想.md](UniBoard構想.md) を参照。

## 動かし方

```
pip install matplotlib        # グラフを作るときに必要（今はなくても動く）
python sample_data.py         # サンプルデータを入れる（uniboard.db を作り直す）
python main.py                # 起動
python -m unittest discover tests   # テスト
```

## 今できているもの

| ファイル | 状態 | 担当 |
|---|---|---|
| `config.py` | ✅ 色・カテゴリ・初期値 | 全員 |
| `db.py` | ✅ 全テーブルと読み書き関数、固定費の自動記録 | C |
| `timeutil.py` | ✅ 日付・時刻の共通処理（日またぎの判定など） | C |
| `salary.py` | ✅ 給料計算・月合計・扶養・実質時給・時給換算 | B |
| `schedule.py` | ✅ 授業の毎週展開・休講/補講・重なり判定 | A |
| `attendance.py` | ✅ 実質欠席数・危険度・危ない順・1コマの値段 | C |
| `main.py` | ✅ タブ4つ（中身は未作成）＋今日のまとめ | C |
| `sample_data.py` | ✅ 2か月分のサンプル | C |
| `calendar_tab.py` | ⬜ 未作成 | A |
| `money_tab.py` | ⬜ 未作成 | B |
| `attendance_tab.py` | ✅ その日の授業の出欠記録・危ない順の一覧・履歴の修正・1コマの値段 | C |
| `settings_tab.py` | ✅ 学期・お金・時限・授業・休講補講・バイト先・固定費 | C |
| `simulator.py` | ⬜ 未作成 | B |

## タブの作り方（共通ルール）

各タブのファイルに `build(parent)` 関数を作り、`ttk.Frame` を返す。
ファイルを置けば `main.py` が自動で読み込む（ないうちは「作成中」と表示される）。

```python
# calendar_tab.py
from tkinter import ttk
import schedule, salary, db

def build(parent):
    frame = ttk.Frame(parent)
    # ここに画面を作る
    return frame
```

- SQL は書かずに `db.py` の関数を使う
- 計算は画面のファイルに書かず、`salary.py` / `schedule.py` / `attendance.py` に関数を足す（テストもつける）
- 関数名や引数を変えるときは全員に連絡する

## よく使う関数

```python
from datetime import date
import db, salary, schedule, attendance

schedule.items_for_range(date(2026,11,30), date(2026,12,6))  # 週表示用：授業＋予定
schedule.find_overlaps(event)          # 予定と重なる授業
salary.calc_shift_pay(event, job)      # シフト1回の給料の内訳
salary.monthly_pay(2026, 12)           # 月のバイト代
salary.fuyo_status(2026)               # 扶養ラインまでの残り
salary.effective_hourly_wage()         # 実質時給（時給換算に使う）
attendance.risk_ranking()              # 単位が危ない順
attendance.class_price()               # 1コマの値段
attendance.sessions_on(date(2026,12,7))   # その日の授業の回＋記録済みの出欠
```

設定タブで授業・バイト先・固定費を登録できるので、自分のタブを作るときのデータ入力にも使えます。
