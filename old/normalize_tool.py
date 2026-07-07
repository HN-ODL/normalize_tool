# -*- coding: utf-8 -*-
"""
日本語テキスト正規化ツール (SudachiPy使用)
- CSVファイルを読み込み、指定列のテキストを正規化（表記統一）して保存します。
- 出力されたファイルは、kh_coocnet_v16.py でそのまま利用できます。
"""
import os, sys, traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import pandas as pd

# SudachiPyのインポート確認
try:
    from sudachipy import tokenizer, dictionary
    SUDACHI_AVAILABLE = True
except ImportError:
    SUDACHI_AVAILABLE = False

class NormalizeApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("日本語テキスト正規化ツール (v1.0)")
        self.geometry("600x250")
        self.resizable(False, False)

        self.file_path = tk.StringVar()
        self.text_col = tk.StringVar()
        self.status = tk.StringVar(value="待機中")

        self._init_ui()

        if not SUDACHI_AVAILABLE:
            messagebox.showerror("エラー", "SudachiPyが見つかりません。\npip install sudachipy sudachidict_core\nを実行してください。")
            self.destroy()

    def _init_ui(self):
        # ファイル選択
        lbl_f = ttk.Label(self, text="対象CSVファイル:")
        lbl_f.place(x=20, y=20)
        
        ent_f = ttk.Entry(self, textvariable=self.file_path, width=50)
        ent_f.place(x=20, y=45)
        
        btn_f = ttk.Button(self, text="参照", command=self._choose_file)
        btn_f.place(x=480, y=43)

        # カラム選択
        lbl_c = ttk.Label(self, text="正規化する列名 (テキスト列):")
        lbl_c.place(x=20, y=85)
        
        self.cb_col = ttk.Combobox(self, textvariable=self.text_col, state="readonly", width=30)
        self.cb_col.place(x=20, y=110)

        # 実行ボタン
        btn_run = ttk.Button(self, text="正規化を実行して保存", command=self._run_normalization)
        btn_run.place(x=20, y=160, width=540, height=40)

        # ステータスバー
        lbl_st = ttk.Label(self, textvariable=self.status, relief=tk.SUNKEN, anchor="w")
        lbl_st.pack(side=tk.BOTTOM, fill=tk.X)

    def _choose_file(self):
        path = filedialog.askopenfilename(filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")])
        if path:
            self.file_path.set(path)
            self._load_columns(path)

    def _load_columns(self, path):
        try:
            # エンコーディング自動判別
            df = None
            for enc in ["utf-8-sig", "utf-8", "cp932"]:
                try:
                    df = pd.read_csv(path, encoding=enc, nrows=1)
                    break
                except:
                    continue
            
            if df is not None:
                cols = df.columns.tolist()
                self.cb_col["values"] = cols
                # 'text'っぽい列を自動選択
                for c in cols:
                    if "text" in c or "txt" in c or "回答" in c or "内容" in c:
                        self.cb_col.set(c)
                        break
                if not self.cb_col.get() and cols:
                    self.cb_col.set(cols[0])
                self.status.set(f"読み込み成功: {len(cols)}列")
            else:
                self.status.set("読み込み失敗: エンコーディング不明")
        except Exception as e:
            self.status.set(f"エラー: {e}")

    def _run_normalization(self):
        path = self.file_path.get()
        col = self.text_col.get()
        
        if not path or not os.path.isfile(path):
            messagebox.showwarning("注意", "ファイルを選択してください。")
            return
        if not col:
            messagebox.showwarning("注意", "列を選択してください。")
            return

        self.status.set("処理中... (Sudachi辞書ロード中)")
        self.update()

        try:
            # Sudachi初期化
            tokenizer_obj = dictionary.Dictionary().create()
            mode = tokenizer.Tokenizer.SplitMode.A # v16に近い粒度にするためAモード推奨

            # データ読み込み
            df = pd.read_csv(path, encoding="utf-8-sig") # 読み込みはutf-8-sig推奨
        except UnicodeDecodeError:
             df = pd.read_csv(path, encoding="cp932")

        self.status.set(f"処理中... ({len(df)}行を正規化中)")
        self.update()

        # 正規化処理関数
        def normalize_text(text):
            if not isinstance(text, str):
                return ""
            tokens = tokenizer_obj.tokenize(text, mode)
            # 各単語を「正規化形」に置き換えて結合
            # 例: "子供" -> "子ども", "打込む" -> "打ち込む"
            return "".join([t.normalized_form() for t in tokens])

        try:
            # 適用
            df[col] = df[col].apply(normalize_text)

            # 保存
            base, ext = os.path.splitext(path)
            out_path = f"{base}_normalized{ext}"
            df.to_csv(out_path, index=False, encoding="utf-8-sig")

            self.status.set("完了")
            messagebox.showinfo("完了", f"正規化が完了しました。\n\n出力ファイル:\n{out_path}\n\nこのファイルを v16 で読み込んでください。")

        except Exception as e:
            traceback.print_exc()
            messagebox.showerror("エラー", f"処理中にエラーが発生しました:\n{e}")
            self.status.set("エラー発生")

if __name__ == "__main__":
    NormalizeApp().mainloop()