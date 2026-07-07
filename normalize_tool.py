# -*- coding: utf-8 -*-
"""
日本語テキスト正規化ツール v2.0 (SudachiPy使用)
- CSVファイルを読み込み、指定列のテキストを正規化(表記統一)して保存します。
- 出力されたファイルは、kh_coocnet_v16.py でそのまま利用できます。

v1.0 からの改善点:
- 例外処理を全面見直し(辞書ロード失敗・読込失敗時も必ずエラー表示)
- エンコーディング判定を共通関数化(列読込と実行時で同一ロジック)
- Sudachiの入力長制限(約49KB)対策として長文を自動分割
- バックグラウンドスレッド処理+進捗バーでGUIフリーズを防止
- 元列を残し「{列名}_normalized」列として追加(上書きオプションあり)
- 辞書を初回ロード後キャッシュして2回目以降を高速化
- 出力ファイル既存時に上書き確認
- 英数字間のスペース保持
- 列名の自動選択を大文字小文字非依存に
"""
import os
import re
import threading
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import pandas as pd

# SudachiPyのインポート確認
try:
    from sudachipy import tokenizer, dictionary
    SUDACHI_AVAILABLE = True
except ImportError:
    SUDACHI_AVAILABLE = False

ENCODINGS = ["utf-8-sig", "utf-8", "cp932"]
# Sudachiの入力上限は49149バイト。安全マージンをとって分割する
MAX_CHUNK_BYTES = 40000
SENTENCE_SPLIT_RE = re.compile(r"(?<=[。!?!?\n])")


def read_csv_auto(path, **kwargs):
    """エンコーディングを自動判別してCSVを読み込む。失敗時は例外を送出。"""
    last_err = None
    for enc in ENCODINGS:
        try:
            return pd.read_csv(path, encoding=enc, **kwargs), enc
        except (UnicodeDecodeError, UnicodeError) as e:
            last_err = e
            continue
    raise ValueError(f"エンコーディングを判別できませんでした ({ENCODINGS}): {last_err}")


def split_long_text(text, max_bytes=MAX_CHUNK_BYTES):
    """Sudachiの入力長制限対策。文境界を優先して max_bytes 以下に分割する。"""
    if len(text.encode("utf-8")) <= max_bytes:
        return [text]
    chunks = []
    current = ""
    for sent in SENTENCE_SPLIT_RE.split(text):
        if not sent:
            continue
        # 1文自体が長すぎる場合は強制分割
        while len(sent.encode("utf-8")) > max_bytes:
            cut = max_bytes // 4  # 1文字最大4バイト想定で安全な文字数
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sent[:cut])
            sent = sent[cut:]
        if len((current + sent).encode("utf-8")) > max_bytes:
            chunks.append(current)
            current = sent
        else:
            current += sent
    if current:
        chunks.append(current)
    return chunks


class NormalizeApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("日本語テキスト正規化ツール (v2.0)")
        self.geometry("600x320")
        self.resizable(False, False)

        self.file_path = tk.StringVar()
        self.text_col = tk.StringVar()
        self.overwrite_col = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="待機中")

        self._tokenizer = None   # 辞書キャッシュ
        self._worker = None

        self._init_ui()

        if not SUDACHI_AVAILABLE:
            messagebox.showerror(
                "エラー",
                "SudachiPyが見つかりません。\n"
                "pip install sudachipy sudachidict_core\nを実行してください。")
            self.destroy()

    def _init_ui(self):
        frm = ttk.Frame(self, padding=20)
        frm.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # ファイル選択
        ttk.Label(frm, text="対象CSVファイル:").grid(row=0, column=0, sticky="w")
        ent_f = ttk.Entry(frm, textvariable=self.file_path, width=52)
        ent_f.grid(row=1, column=0, sticky="w", pady=(2, 10))
        ttk.Button(frm, text="参照", command=self._choose_file).grid(
            row=1, column=1, sticky="w", padx=(8, 0), pady=(2, 10))

        # カラム選択
        ttk.Label(frm, text="正規化する列名 (テキスト列):").grid(row=2, column=0, sticky="w")
        self.cb_col = ttk.Combobox(frm, textvariable=self.text_col,
                                   state="readonly", width=32)
        self.cb_col.grid(row=3, column=0, sticky="w", pady=(2, 8))

        # 上書きオプション
        ttk.Checkbutton(
            frm, text="元の列を上書きする(OFF: 「列名_normalized」列を追加)",
            variable=self.overwrite_col).grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 10))

        # 実行ボタン
        self.btn_run = ttk.Button(frm, text="正規化を実行して保存",
                                  command=self._start_normalization)
        self.btn_run.grid(row=5, column=0, columnspan=2, sticky="ew", ipady=8)

        # 進捗バー
        self.progress = ttk.Progressbar(frm, mode="determinate")
        self.progress.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(10, 0))

        # ステータスバー
        ttk.Label(self, textvariable=self.status, relief=tk.SUNKEN,
                  anchor="w").pack(side=tk.BOTTOM, fill=tk.X)

    # ---------- ファイル/列読込 ----------
    def _choose_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")])
        if path:
            self.file_path.set(path)
            self._load_columns(path)

    def _load_columns(self, path):
        try:
            df, enc = read_csv_auto(path, nrows=1)
            cols = df.columns.tolist()
            self.cb_col["values"] = cols
            self.cb_col.set("")
            # 'text'っぽい列を自動選択(大文字小文字非依存)
            for c in cols:
                cl = str(c).lower()
                if "text" in cl or "txt" in cl or "回答" in c or "内容" in c:
                    self.cb_col.set(c)
                    break
            if not self.cb_col.get() and cols:
                self.cb_col.set(cols[0])
            self.status.set(f"読み込み成功: {len(cols)}列 (encoding={enc})")
        except Exception as e:
            self.cb_col["values"] = []
            self.cb_col.set("")
            self.status.set(f"エラー: {e}")
            messagebox.showerror("読み込みエラー", str(e))

    # ---------- 正規化処理 ----------
    def _get_tokenizer(self):
        if self._tokenizer is None:
            self._tokenizer = dictionary.Dictionary().create()
        return self._tokenizer

    def _normalize_text(self, text, tokenizer_obj, mode):
        if not isinstance(text, str) or not text:
            return text  # NaN・空はそのまま返す(欠損情報を保持)
        parts = []
        for chunk in split_long_text(text):
            tokens = tokenizer_obj.tokenize(chunk, mode)
            buf = []
            prev_end = 0
            for t in tokens:
                # 元テキストでトークン間に空白があれば保持(英文対応)
                if t.begin() > prev_end and chunk[prev_end:t.begin()].strip() == "":
                    buf.append(chunk[prev_end:t.begin()])
                buf.append(t.normalized_form())
                prev_end = t.end()
            parts.append("".join(buf))
        return "".join(parts)

    def _start_normalization(self):
        path = self.file_path.get()
        col = self.text_col.get()

        if not path or not os.path.isfile(path):
            messagebox.showwarning("注意", "ファイルを選択してください。")
            return
        if not col:
            messagebox.showwarning("注意", "列を選択してください。")
            return

        # 出力先の決定と上書き確認
        base, ext = os.path.splitext(path)
        out_path = f"{base}_normalized{ext}"
        if os.path.exists(out_path):
            if not messagebox.askyesno(
                    "確認", f"出力ファイルが既に存在します。上書きしますか?\n\n{out_path}"):
                return

        self.btn_run.config(state="disabled")
        self.progress["value"] = 0
        self.status.set("処理中... (Sudachi辞書ロード中)")

        self._worker = threading.Thread(
            target=self._run_normalization, args=(path, col, out_path), daemon=True)
        self._worker.start()

    def _run_normalization(self, path, col, out_path):
        """ワーカースレッドで実行。GUI更新は after() 経由で行う。"""
        try:
            tokenizer_obj = self._get_tokenizer()
            mode = tokenizer.Tokenizer.SplitMode.A  # v16に近い粒度にするためAモード推奨

            df, enc = read_csv_auto(path)
            if col not in df.columns:
                raise ValueError(f"列「{col}」がファイルに存在しません。")

            total = len(df)
            self._set_status(f"処理中... ({total}行を正規化中)")

            out_col = col if self.overwrite_col.get() else f"{col}_normalized"
            results = []
            for i, val in enumerate(df[col]):
                results.append(self._normalize_text(val, tokenizer_obj, mode))
                if (i + 1) % 100 == 0 or i + 1 == total:
                    self._set_progress((i + 1) / total * 100)
                    self._set_status(f"処理中... ({i + 1}/{total}行)")
            df[out_col] = results

            df.to_csv(out_path, index=False, encoding="utf-8-sig")

            self._set_status("完了")
            self.after(0, lambda: messagebox.showinfo(
                "完了",
                f"正規化が完了しました。\n\n出力ファイル:\n{out_path}\n"
                f"(正規化結果の列: {out_col})\n\n"
                "このファイルを v16 で読み込んでください。"))
        except Exception as e:
            traceback.print_exc()
            msg = str(e)
            self._set_status("エラー発生")
            self.after(0, lambda: messagebox.showerror(
                "エラー", f"処理中にエラーが発生しました:\n{msg}"))
        finally:
            self.after(0, lambda: self.btn_run.config(state="normal"))

    # ---------- スレッドセーフなGUI更新 ----------
    def _set_status(self, text):
        self.after(0, lambda: self.status.set(text))

    def _set_progress(self, value):
        self.after(0, lambda: self.progress.config(value=value))


if __name__ == "__main__":
    app = NormalizeApp()
    app.mainloop()
