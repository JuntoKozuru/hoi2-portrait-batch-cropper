#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hoi2_portrait_batch_cropper.py

Hearts of Iron 2 の閣僚/司令官アイコン用に、複数のPNG画像から
36x50 (幅x高さ) のBMP画像を一括生成するGUIツール。

- 複数PNGをまとめて読み込み(ファイル選択 or ドラッグ&ドロップ)
- リストから1枚ずつ選び、ドラッグで切り出し範囲を調整
- 「この切り出し範囲(相対位置)を全員に適用」で構図が近い画像に一括反映
- 出力フォルダを指定して、元のファイル名 or 連番で一括保存
- 出力は 24bit(フルカラー) / 8bit(256色, 適応パレット) / グレースケール / モノクロ(2値) から選択

必要ライブラリ:
    pip install pillow
    pip install tkinterdnd2   # ドラッグ&ドロップを使う場合(任意)

tkinterdnd2 が入っていない場合でも、「PNGを追加...」ボタンによる
ファイル選択は通常通り使えます(ドラッグ&ドロップのみ無効になります)。

使い方:
    python3 hoi2_portrait_batch_cropper.py
"""

import os
import json
import sys
import types
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser
from PIL import Image, ImageTk, ImageColor

try:
    # tkinterdnd2 (および tkinterdnd2-universal) は内部で
    # `from tkinter import tix` を実行しているが、tkinter.tix は
    # Python 3.13 で廃止されており、そのままだと import に失敗する。
    # TixTk クラス(未使用)の定義解決に必要な属性だけ持つダミーモジュールを
    # 差し込むことで、Tix機能を使わずに import エラーだけ回避する。
    if "tkinter.tix" not in sys.modules:
        try:
            from tkinter import tix as _real_tix  # noqa: F401  (存在すればそのまま使う)
        except ImportError:
            _fake_tix = types.ModuleType("tkinter.tix")
            _fake_tix.Tk = tk.Tk  # TixTk(tix.Tk, DnDWrapper) の解決用ダミー
            tk.tix = _fake_tix
            sys.modules["tkinter.tix"] = _fake_tix

    from tkinterdnd2 import TkinterDnD, DND_FILES
    DND_AVAILABLE = True
except Exception as _dnd_import_error:  # ImportError以外の予期しない例外も含めて捕捉する
    DND_AVAILABLE = False
    print(f"[起動] tkinterdnd2の読み込みに失敗しました: {type(_dnd_import_error).__name__}: "
          f"{_dnd_import_error}", flush=True)

print(f"[起動] Python: {sys.executable}", flush=True)
print(f"[起動] DND_AVAILABLE = {DND_AVAILABLE}", flush=True)

# ---- 用途別の出力サイズプリセット ----
PRESETS = {
    "leader": {"label": "閣僚/司令官 (36×50)", "w": 36, "h": 50},
    "research": {"label": "研究機関 (96×96)", "w": 96, "h": 96},
}
DEFAULT_PRESET_KEY = "leader"

# 入力として受け付ける画像の拡張子(PNG以外にBMP/JPEGなども読み込み可能)
SUPPORTED_EXTENSIONS = (".png", ".bmp", ".jpg", ".jpeg", ".gif", ".tiff", ".tif", ".webp")

# 切り出し範囲を記憶するJSONファイル(スクリプトと同じフォルダに保存)
MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crop_memory.json")

HANDLE_SIZE = 8  # リサイズハンドルの表示サイズ(px, キャンバス座標)
CANVAS_MAX = 400  # 画像編集キャンバスの最大辺(px) — 元画像サイズに応じて倍率を自動調整
PANEL_WIDTH = 280  # 右パネル(スクロール可能領域)の幅(px)


class ImageEntry:
    """1枚の画像と、プリセットごとの切り出し状態・定義データを保持"""
    def __init__(self, path):
        self.path = path
        self.image = Image.open(path).convert("RGBA")
        self.w, self.h = self.image.size
        # プリセットキー -> {"x":, "y":, "w":, "h":} のキャッシュ(セッション内の切り替え用)
        self.crops = {}
        # 現在アクティブなプリセットに対応する切り出し範囲(呼び出し側が都度セットする)
        self.sel_x = 0.0
        self.sel_y = 0.0
        self.sel_w = float(self.w)
        self.sel_h = float(self.h)
        # この画像専用の定義データ(Country/Rank/Traitsなど)。キーが無い項目はデフォルト値を使う
        self.def_data = {}

    @property
    def name(self):
        return os.path.basename(self.path)

    @staticmethod
    def default_crop_for_aspect(img_w, img_h, aspect):
        if img_w / img_h > aspect:
            h = img_h
            w = h * aspect
        else:
            w = img_w
            h = w / aspect
        return {"x": (img_w - w) / 2, "y": (img_h - h) / 2, "w": w, "h": h}


class BatchCropperApp:
    def __init__(self, root):
        self.root = root
        self.root.title("HOI2 アイコン一括生成ツール")

        self.entries = []
        self.current = None
        self.scale = 1.0
        self.tk_image = None

        self.drag_mode = None
        self.drag_corner = None
        self.resize_anchor = (0, 0)
        self.drag_start = (0, 0)
        self.sel_start = (0, 0, 0, 0)

        # 出力サイズプリセット
        self.preset_key = DEFAULT_PRESET_KEY
        self.out_w = PRESETS[self.preset_key]["w"]
        self.out_h = PRESETS[self.preset_key]["h"]
        self.aspect = self.out_w / self.out_h
        self.preset_var = tk.StringVar(value=self.preset_key)

        # 切り出し範囲の永続記憶(ファイルパス -> プリセット -> {x,y,w,h})
        self.crop_memory = self._load_crop_memory()

        self.color_mode = tk.StringVar(value="RGB")
        self.bg_color = tk.StringVar(value="#FFFFFF")  # 透過部分を合成する背景色
        self.out_dir = tk.StringVar(value="")

        # ファイル名オプション: "original"(元のファイル名を維持) / "sequential"(連番)
        self.naming_mode = tk.StringVar(value="original")
        self.name_prefix = tk.StringVar(value="M")
        self.name_start = tk.IntVar(value=1)
        self.name_digits = tk.IntVar(value=0)  # 0 = ゼロ埋めなし(HOI2標準: M1, M2, ...)

        # 司令官データ定義テキスト(連番出力時のみ)関連
        # Name;ID;Country;Rank 3 Year;Rank 2 Year;Rank 1 Year;Rank 0 Year;Ideal Rank;
        # Max Skill;Traits;Skill;Experience;Loyalty;Type;Picture;Start Year;End Year;x
        self.export_txt = tk.BooleanVar(value=True)
        self.txt_filename = tk.StringVar(value="leaders.txt")

        # 各項目の実際のデフォルト値(入力欄を空にした場合のフォールバック)
        self.FIELD_DEFAULTS = {
            "country": "JAP",
            "rank3": "1930",
            "rank2": "1990",
            "rank1": "1990",
            "rank0": "1990",
            "ideal_rank": "0",
            "max_skill": "5",
            "traits": "Traits",
            "skill": "3",
            "experience": "0",
            "loyalty": "5",
            "type": "Type",
            "start_year": "1930",
            "end_year": "1990",
        }
        # 各入力欄は最初からデフォルト値を表示しておき、そのまま使うか上書きするかを選べるようにする
        self.field_country = tk.StringVar(value=self.FIELD_DEFAULTS["country"])
        self.field_rank3 = tk.StringVar(value=self.FIELD_DEFAULTS["rank3"])
        self.field_rank2 = tk.StringVar(value=self.FIELD_DEFAULTS["rank2"])
        self.field_rank1 = tk.StringVar(value=self.FIELD_DEFAULTS["rank1"])
        self.field_rank0 = tk.StringVar(value=self.FIELD_DEFAULTS["rank0"])
        self.field_ideal_rank = tk.StringVar(value=self.FIELD_DEFAULTS["ideal_rank"])
        self.field_max_skill = tk.StringVar(value=self.FIELD_DEFAULTS["max_skill"])
        self.field_traits = tk.StringVar(value=self.FIELD_DEFAULTS["traits"])
        self.field_skill = tk.StringVar(value=self.FIELD_DEFAULTS["skill"])
        self.field_experience = tk.StringVar(value=self.FIELD_DEFAULTS["experience"])
        self.field_loyalty = tk.StringVar(value=self.FIELD_DEFAULTS["loyalty"])
        self.field_type = tk.StringVar(value=self.FIELD_DEFAULTS["type"])
        self.field_start_year = tk.StringVar(value=self.FIELD_DEFAULTS["start_year"])
        self.field_end_year = tk.StringVar(value=self.FIELD_DEFAULTS["end_year"])
        # Name欄: デフォルトは画像ごとに元ファイル名(拡張子なし)を使うため、固定デフォルト値は持たない
        self.field_name = tk.StringVar(value="")

        # フィールドキー(FIELD_DEFAULTSと同じ)-> StringVar の対応表(画像ごとの保存/復元に使う)
        self.DEF_FIELD_VARS = {
            "name": self.field_name,
            "country": self.field_country,
            "rank3": self.field_rank3,
            "rank2": self.field_rank2,
            "rank1": self.field_rank1,
            "rank0": self.field_rank0,
            "ideal_rank": self.field_ideal_rank,
            "max_skill": self.field_max_skill,
            "traits": self.field_traits,
            "skill": self.field_skill,
            "experience": self.field_experience,
            "loyalty": self.field_loyalty,
            "type": self.field_type,
            "start_year": self.field_start_year,
            "end_year": self.field_end_year,
        }

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._fit_window_to_screen()

    def _fit_window_to_screen(self):
        """ウィンドウが画面からはみ出さないよう、初期サイズを1024x768と画面サイズの
        小さい方に合わせて調整する(要求サイズがそれより小さければそのまま使う)"""
        self.root.update_idletasks()
        req_w = self.root.winfo_reqwidth()
        req_h = self.root.winfo_reqheight()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        # 1024x768 と、タスクバー等を考慮した画面の90%/85%のうち、小さい方を上限にする
        max_w = min(1024, int(screen_w * 0.9))
        max_h = min(768, int(screen_h * 0.85))
        width = min(req_w, max_w)
        height = min(req_h, max_h)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(min(700, width), min(500, height))
        self.root.resizable(True, True)

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        top.pack(side=tk.TOP, fill=tk.X)
        ttk.Button(top, text="画像を追加...", command=self.add_images).pack(side=tk.LEFT)
        ttk.Button(top, text="全選択", command=self.select_all_images).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(top, text="選択中を削除", command=self.remove_selected).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(top, text="この範囲を全員に適用", command=self.apply_to_all).pack(side=tk.LEFT, padx=(16, 0))
        ttk.Button(top, text="選択をリセット", command=self.reset_current_selection).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(top, text="出力サイズ:").pack(side=tk.LEFT, padx=(16, 0))
        for key, info in PRESETS.items():
            ttk.Radiobutton(top, text=info["label"], value=key,
                             variable=self.preset_var, command=self.on_preset_changed).pack(
                side=tk.LEFT, padx=(6, 0))

        main = ttk.Frame(self.root, padding=8)
        main.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        main.columnconfigure(1, weight=1)

        left = ttk.Frame(main)
        left.grid(row=0, column=0, sticky="n")
        ttk.Label(left, text="読み込んだ画像", font=("", 10, "bold")).pack(anchor="w")
        self.listbox = tk.Listbox(left, width=22, height=22, exportselection=False,
                                   selectmode=tk.EXTENDED)
        self.listbox.pack(side=tk.LEFT, fill=tk.Y)
        self.listbox.bind("<<ListboxSelect>>", self.on_select_listbox)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=self.listbox.yview)
        scrollbar.pack(side=tk.LEFT, fill=tk.Y)
        self.listbox.config(yscrollcommand=scrollbar.set)

        center = ttk.Frame(main, padding=(12, 0))
        center.grid(row=0, column=1, sticky="n")
        self.canvas = tk.Canvas(center, bg="#222222", width=CANVAS_MAX, height=CANVAS_MAX,
                                 highlightthickness=1, highlightbackground="#888888", takefocus=1)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        # 十字キーで選択範囲を1pxずつ移動できるようにする(キャンバスにフォーカスがある時のみ)
        for seq, (dx, dy) in {
            "<Up>": (0, -1), "<Down>": (0, 1), "<Left>": (-1, 0), "<Right>": (1, 0),
        }.items():
            self.canvas.bind(seq, lambda e, dx=dx, dy=dy: self._nudge_selection(dx, dy))
        ttk.Label(center, text="※ キャンバスをクリックすると十字キーで1pxずつ移動できます",
                  foreground="#666666", font=("", 8)).pack(anchor="w", pady=(4, 0))

        dnd_ok = False
        if DND_AVAILABLE:
            try:
                for widget in (self.listbox, self.canvas, self.root):
                    widget.drop_target_register(DND_FILES)
                    widget.dnd_bind("<<Drop>>", self.on_drop)
                dnd_ok = True
                print("[DnD] 登録成功。tkdndバージョン:", getattr(self.root, "TkdndVersion", "不明"), flush=True)
            except Exception as e:
                print("[DnD] 登録に失敗しました:", repr(e), flush=True)

        if dnd_ok:
            self.dnd_hint = "画像ファイル(PNG/BMP/JPG等)/フォルダをドラッグ&ドロップでも追加できます"
        elif DND_AVAILABLE:
            self.dnd_hint = "(D&Dの初期化に失敗しました。コンソールのエラーを確認してください)"
        else:
            self.dnd_hint = "(ドラッグ&ドロップを使うには: pip install tkinterdnd2)"

        panel_container = ttk.Frame(main)
        panel_container.grid(row=0, column=2, sticky="n")
        panel_canvas = tk.Canvas(panel_container, width=PANEL_WIDTH, highlightthickness=0)
        panel_scrollbar = ttk.Scrollbar(panel_container, orient="vertical", command=panel_canvas.yview)
        panel_canvas.configure(yscrollcommand=panel_scrollbar.set)
        panel_canvas.pack(side=tk.LEFT, fill=tk.Y, expand=True)
        panel_scrollbar.pack(side=tk.LEFT, fill=tk.Y)

        panel = ttk.Frame(panel_canvas, padding=(12, 0))
        panel_window = panel_canvas.create_window((0, 0), window=panel, anchor="nw")

        def _on_panel_configure(event):
            panel_canvas.configure(scrollregion=panel_canvas.bbox("all"))
            panel_canvas.config(height=panel.winfo_reqheight())

        def _on_panel_canvas_configure(event):
            panel_canvas.itemconfig(panel_window, width=event.width)

        panel.bind("<Configure>", _on_panel_configure)
        panel_canvas.bind("<Configure>", _on_panel_canvas_configure)

        def _on_panel_mousewheel(event):
            # Windows/Mac は event.delta、Linuxは event.num(4/5)で扱いが異なる
            if event.num == 4:
                panel_canvas.yview_scroll(-1, "units")
            elif event.num == 5:
                panel_canvas.yview_scroll(1, "units")
            else:
                panel_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def _bind_panel_wheel(event):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                panel_canvas.bind_all(seq, _on_panel_mousewheel)

        def _unbind_panel_wheel(event):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                panel_canvas.unbind_all(seq)

        # マウスカーソルが右パネル上にあるときだけホイールスクロールを有効にする
        panel_canvas.bind("<Enter>", _bind_panel_wheel)
        panel_canvas.bind("<Leave>", _unbind_panel_wheel)
        panel.bind("<Enter>", _bind_panel_wheel)
        panel.bind("<Leave>", _unbind_panel_wheel)

        row = 0
        ttk.Label(panel, text="出力カラーモード", font=("", 10, "bold")).grid(
            row=row, column=0, columnspan=4, sticky="w")
        row += 1

        self.COLOR_MODE_OPTIONS = [
            ("24bit フルカラー (推奨)", "RGB"),
            ("8bit 256色 (適応パレット)", "P"),
            ("グレースケール", "L"),
        ]
        self._color_mode_code_by_label = dict(self.COLOR_MODE_OPTIONS)
        self._color_mode_label_by_code = {code: label for label, code in self.COLOR_MODE_OPTIONS}
        self.color_mode_display = tk.StringVar(
            value=self._color_mode_label_by_code[self.color_mode.get()])
        color_mode_combo = ttk.Combobox(
            panel, textvariable=self.color_mode_display, state="readonly", width=24,
            values=[label for label, _ in self.COLOR_MODE_OPTIONS])
        color_mode_combo.grid(row=row, column=0, columnspan=4, sticky="ew")
        color_mode_combo.bind("<<ComboboxSelected>>", self.on_color_mode_selected)
        row += 1

        bg_frame = ttk.Frame(panel)
        bg_frame.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        row += 1
        ttk.Label(bg_frame, text="透過部分の背景色").grid(row=0, column=0, sticky="w")
        self.bg_swatch = tk.Canvas(bg_frame, width=20, height=20, bg=self.bg_color.get(),
                                    highlightthickness=1, highlightbackground="#888888")
        self.bg_swatch.grid(row=0, column=1, padx=(6, 4))
        ttk.Button(bg_frame, text="色を選択...", command=self.choose_bg_color).grid(row=0, column=2)

        ttk.Label(panel, text="出力ファイル名", font=("", 10, "bold")).grid(
            row=row, column=0, columnspan=4, sticky="w", pady=(14, 0))
        row += 1
        ttk.Radiobutton(panel, text="元のファイル名を維持 (.bmp)", value="original",
                         variable=self.naming_mode, command=self._toggle_naming).grid(
            row=row, column=0, columnspan=4, sticky="w")
        row += 1
        ttk.Radiobutton(panel, text="連番で出力 (リスト順)", value="sequential",
                         variable=self.naming_mode, command=self._toggle_naming).grid(
            row=row, column=0, columnspan=4, sticky="w")
        row += 1

        naming_frame = ttk.Frame(panel)
        naming_frame.grid(row=row, column=0, columnspan=4, sticky="ew", padx=(18, 0))
        row += 1

        ttk.Label(naming_frame, text="接頭辞").grid(row=0, column=0, sticky="w")
        self.entry_prefix = ttk.Entry(naming_frame, textvariable=self.name_prefix, width=8)
        self.entry_prefix.grid(row=0, column=1, sticky="w", padx=(4, 0))

        ttk.Label(naming_frame, text="開始番号").grid(row=1, column=0, sticky="w")
        self.entry_start = ttk.Entry(naming_frame, textvariable=self.name_start, width=8)
        self.entry_start.grid(row=1, column=1, sticky="w", padx=(4, 0))

        ttk.Label(naming_frame, text="桁数(0=なし)").grid(row=2, column=0, sticky="w")
        self.entry_digits = ttk.Entry(naming_frame, textvariable=self.name_digits, width=8)
        self.entry_digits.grid(row=2, column=1, sticky="w", padx=(4, 0))

        ttk.Checkbutton(panel, text="連番出力時に定義テキストも生成", variable=self.export_txt,
                         command=self._toggle_txt_controls).grid(
            row=row, column=0, columnspan=4, sticky="w", pady=(6, 0))
        row += 1
        txt_frame = ttk.Frame(panel)
        txt_frame.grid(row=row, column=0, columnspan=4, sticky="ew", padx=(18, 0))
        row += 1
        ttk.Label(txt_frame, text="出力ファイル名").grid(row=0, column=0, sticky="w")
        self.entry_txt_filename = ttk.Entry(txt_frame, textvariable=self.txt_filename, width=16)
        self.entry_txt_filename.grid(row=0, column=1, sticky="w", padx=(4, 0))

        # プレビュー(実寸)を、キャンバスの右にラベルを添える形で配置
        preview_frame = ttk.Frame(panel)
        preview_frame.grid(row=row, column=0, columnspan=4, sticky="w", pady=(12, 0))
        row += 1
        # プリセット切り替えでキャンバス自体のサイズは変えない(ウィンドウが揺れるのを防ぐため)。
        # 常に全プリセット中の最大サイズ(実寸)で固定し、描画時に中央寄せする。
        self.preview_canvas_w = max(p["w"] for p in PRESETS.values())
        self.preview_canvas_h = max(p["h"] for p in PRESETS.values())
        self.preview_canvas = tk.Canvas(preview_frame, width=self.preview_canvas_w, height=self.preview_canvas_h,
                                         bg="#444444", highlightthickness=1, highlightbackground="#888888")
        self.preview_canvas.pack(side=tk.LEFT)
        self.preview_label = ttk.Label(preview_frame, text="プレビュー")
        self.preview_label.pack(side=tk.LEFT, padx=(8, 0))

        self._toggle_naming()

        # --- 定義データの固定値(キャンバスの下、リスト+キャンバス幅いっぱいに横並び配置) ---
        def_frame = ttk.Frame(main, padding=(0, 12, 0, 0))
        def_frame.grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Label(def_frame, text="定義データ", font=("", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(def_frame, text="(連番出力時。空欄は初期値のまま)", foreground="#666666",
                  font=("", 8)).grid(row=1, column=0, sticky="w", pady=(0, 4))

        fields_grid = ttk.Frame(def_frame)
        fields_grid.grid(row=2, column=0, sticky="w")
        field_rows = [
            [("Country", self.field_country), ("Rank3", self.field_rank3), ("Rank2", self.field_rank2),
             ("Rank1", self.field_rank1), ("Rank0", self.field_rank0), ("理想Rank", self.field_ideal_rank)],
            [("MaxSkill", self.field_max_skill), ("Skill", self.field_skill), ("Traits", self.field_traits),
             ("Type", self.field_type), ("Exp", self.field_experience), ("Loyalty", self.field_loyalty)],
            [("開始年", self.field_start_year), ("終了年", self.field_end_year)],
        ]
        for r, fields in enumerate(field_rows):
            col = 0
            for label, var in fields:
                ttk.Label(fields_grid, text=label).grid(row=r, column=col, sticky="w", pady=2)
                ttk.Entry(fields_grid, textvariable=var, width=6).grid(
                    row=r, column=col + 1, sticky="w", padx=(2, 12))
                col += 2

        # Name欄: 終了年の右側に配置し、入力欄の右端をLoyaltyの入力欄の右端に揃える
        # (Loyaltyは1行目の6番目のペアで列10=ラベル,列11=入力欄。終了年の次は列4から始まる)
        name_row = len(field_rows) - 1  # 開始年/終了年と同じ行
        ttk.Label(fields_grid, text="Name").grid(row=name_row, column=4, sticky="w", pady=2)
        ttk.Entry(fields_grid, textvariable=self.field_name).grid(
            row=name_row, column=5, columnspan=7, sticky="ew", padx=(2, 0))

        # --- 出力フォルダ(定義データの下段、横幅いっぱい。直接パスを入力することも可能) ---
        outdir_frame = ttk.Frame(main, padding=(0, 10, 0, 0))
        outdir_frame.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Label(outdir_frame, text="出力フォルダ:").pack(side=tk.LEFT)
        ttk.Entry(outdir_frame, textvariable=self.out_dir).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 4))
        ttk.Button(outdir_frame, text="フォルダを選択...", command=self.choose_out_dir).pack(side=tk.LEFT)

        # --- 保存系ボタン(右下の空きスペースを埋める形で配置。一括保存は目立つよう高さを3倍に) ---
        buttons_frame = ttk.Frame(main, padding=(12, 10, 0, 0))
        buttons_frame.grid(row=1, column=2, rowspan=2, sticky="nsew")
        self.batch_button = tk.Button(buttons_frame, text="全 0 枚を一括保存 (BMP)", command=self.batch_save,
                                       height=3, font=("", 10, "bold"))
        self.batch_button.pack(fill=tk.X, side=tk.TOP, pady=(0, 8))
        ttk.Button(buttons_frame, text="定義テキストのみ書き出し", command=self.export_text_only).pack(
            fill=tk.X, side=tk.TOP)

        initial_status = f"画像を追加してください(PNG/BMP/JPG対応)  {self.dnd_hint}"
        self.status = ttk.Label(self.root, text=initial_status, padding=6)
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

    def _nudge_selection(self, dx, dy):
        """十字キーで選択範囲を1pxずつ移動する"""
        if self.current is None:
            return
        e = self.current
        e.sel_x += dx
        e.sel_y += dy
        self._clamp_entry(e)
        self._redraw_selection()
        self.update_preview()
        self._commit_crop_to_memory(e)

    def on_color_mode_selected(self, event=None):
        self.color_mode.set(self._color_mode_code_by_label[self.color_mode_display.get()])
        self.update_preview()

    def choose_bg_color(self):
        _, hex_color = colorchooser.askcolor(color=self.bg_color.get(), title="背景色を選択")
        if hex_color:
            self.bg_color.set(hex_color)
            self.bg_swatch.config(bg=hex_color)
            self.update_preview()

    def add_images(self):
        paths = filedialog.askopenfilenames(filetypes=[
            ("画像ファイル", "*.png *.bmp *.jpg *.jpeg *.gif *.tiff *.webp"),
            ("PNG images", "*.png"),
            ("BMP images", "*.bmp"),
            ("JPEG images", "*.jpg *.jpeg"),
            ("All files", "*.*"),
        ])
        if not paths:
            return
        self._add_paths(paths)

    def _add_paths(self, paths):
        """パスのリストを検証してエントリに追加する(ファイル選択・D&D共通)"""
        added = 0
        skipped = []

        def _append_entry(fpath):
            entry = ImageEntry(fpath)
            self._init_entry_crop(entry)
            self.entries.append(entry)
            self.listbox.insert(tk.END, os.path.basename(fpath))

        for p in paths:
            if os.path.isdir(p):
                # フォルダがドロップされた場合は中の対応画像を拾う
                try:
                    for fn in sorted(os.listdir(p)):
                        if fn.lower().endswith(SUPPORTED_EXTENSIONS):
                            paths_from_dir = os.path.join(p, fn)
                            try:
                                _append_entry(paths_from_dir)
                                added += 1
                            except Exception as e:
                                skipped.append(f"{fn}: {e}")
                except Exception as e:
                    skipped.append(f"{p}: {e}")
                continue
            if not p.lower().endswith(SUPPORTED_EXTENSIONS):
                skipped.append(f"{os.path.basename(p)}: 対応していない拡張子です")
                continue
            try:
                _append_entry(p)
                added += 1
            except Exception as e:
                skipped.append(f"{os.path.basename(p)}: {e}")

        self._update_batch_label()
        if self.current is None and self.entries:
            self.listbox.selection_set(0)
            self.on_select_listbox(None)

        msg = f"{added} 枚追加しました(合計 {len(self.entries)} 枚)"
        if skipped:
            msg += f" / スキップ {len(skipped)} 件"
        self.status.config(text=msg)
        if skipped:
            messagebox.showwarning("一部スキップしました", "\n".join(skipped[:20]))

    def on_drop(self, event):
        print("[DnD] Dropイベント受信:", event.data, flush=True)
        # ドロップされたパス文字列(スペース含みはブレース囲み)をリスト化
        paths = self.root.tk.splitlist(event.data)
        self._add_paths(paths)

    def remove_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        # 複数選択されている場合はまとめて削除する(後ろのインデックスから消す)
        for idx in sorted(sel, reverse=True):
            del self.entries[idx]
            self.listbox.delete(idx)
        self.current = None
        self.canvas.delete("all")
        self._update_batch_label()
        if self.entries:
            new_idx = min(sel[0], len(self.entries) - 1)
            self.listbox.selection_set(new_idx)
            self.on_select_listbox(None)

    def select_all_images(self):
        if not self.entries:
            return
        self.listbox.selection_clear(0, tk.END)
        self.listbox.selection_set(0, tk.END)

    def _update_batch_label(self):
        self.batch_button.config(text=f"全 {len(self.entries)} 枚を一括保存 (BMP)")

    # ------------------------------------------------------------------
    # 切り出し範囲の永続記憶(JSON) / プリセット切り替え
    # ------------------------------------------------------------------
    def _load_crop_memory(self):
        try:
            if os.path.exists(MEMORY_FILE):
                with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            print("[Memory] 読み込みに失敗しました:", repr(e))
        return {}

    def _save_crop_memory(self):
        try:
            with open(MEMORY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.crop_memory, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("[Memory] 書き込みに失敗しました:", repr(e))

    def _store_crop_in_memory(self, entry):
        """entryの現在の切り出し範囲を、メモリ上のキャッシュ(crops)と永続辞書(crop_memory)に反映する
        (ディスクへの書き込みは行わない。まとめて書きたい場合は呼び出し側で _save_crop_memory を呼ぶ)"""
        crop = {"x": entry.sel_x, "y": entry.sel_y, "w": entry.sel_w, "h": entry.sel_h}
        entry.crops[self.preset_key] = dict(crop)
        key = os.path.abspath(entry.path)
        self.crop_memory.setdefault(key, {})[self.preset_key] = crop

    def _commit_crop_to_memory(self, entry):
        """1件分の切り出し範囲を記憶し、即座にディスクへ保存する"""
        self._store_crop_in_memory(entry)
        self._save_crop_memory()

    def _init_entry_crop(self, entry):
        """新規に読み込んだ画像に対し、記憶されている切り出し範囲があれば復元し、
        なければ現在のプリセットのアスペクト比に合わせたデフォルト範囲を設定する。
        あわせて、記憶されている定義データ(Country/Traitsなど)があれば復元する。"""
        key = os.path.abspath(entry.path)
        mem = self.crop_memory.get(key, {}).get(self.preset_key)
        if mem:
            crop = dict(mem)
        else:
            crop = ImageEntry.default_crop_for_aspect(entry.w, entry.h, self.aspect)
        entry.sel_x, entry.sel_y, entry.sel_w, entry.sel_h = crop["x"], crop["y"], crop["w"], crop["h"]
        self._clamp_entry(entry)
        entry.crops[self.preset_key] = {
            "x": entry.sel_x, "y": entry.sel_y, "w": entry.sel_w, "h": entry.sel_h
        }
        entry.def_data = dict(self.crop_memory.get(key, {}).get("def_data", {}))

    def _save_current_def_data(self):
        """定義データ入力欄の現在値を、選択中の画像専用のデータとして保存する(ディスクにも反映)"""
        if self.current is None:
            return
        entry = self.current
        entry.def_data = {key: var.get() for key, var in self.DEF_FIELD_VARS.items()}
        mem_key = os.path.abspath(entry.path)
        self.crop_memory.setdefault(mem_key, {})["def_data"] = dict(entry.def_data)
        self._save_crop_memory()

    def _load_def_data_into_fields(self, entry):
        """選択中の画像専用の定義データを入力欄に反映する(無い項目はデフォルト値を表示)。
        Nameのみ、固定デフォルトではなく元ファイル名(拡張子なし)をデフォルトにする。"""
        for key, var in self.DEF_FIELD_VARS.items():
            if key == "name":
                default = os.path.splitext(entry.name)[0]
            else:
                default = self.FIELD_DEFAULTS[key]
            var.set(entry.def_data.get(key, default))

    def on_preset_changed(self):
        new_key = self.preset_var.get()
        if new_key == self.preset_key:
            return

        # 現在編集中のエントリの状態を、切り替え前のプリセットとして確定させておく
        if self.current is not None:
            self._store_crop_in_memory(self.current)

        self.preset_key = new_key
        info = PRESETS[new_key]
        self.out_w, self.out_h = info["w"], info["h"]
        self.aspect = self.out_w / self.out_h

        # 各エントリについて、このプリセット用の切り出し範囲を
        # (1)セッション内キャッシュ (2)ディスク上の記憶 (3)デフォルト の優先順位で復元
        for e in self.entries:
            if new_key in e.crops:
                crop = e.crops[new_key]
            else:
                key = os.path.abspath(e.path)
                mem = self.crop_memory.get(key, {}).get(new_key)
                crop = dict(mem) if mem else ImageEntry.default_crop_for_aspect(e.w, e.h, self.aspect)
                e.crops[new_key] = dict(crop)
            e.sel_x, e.sel_y, e.sel_w, e.sel_h = crop["x"], crop["y"], crop["w"], crop["h"]
            self._clamp_entry(e)

        if self.current is not None:
            self._redraw_selection()
            self.update_preview()

        self.status.config(text=f"出力サイズを {info['label']} に切り替えました")

    def on_close(self):
        if self.current is not None:
            self._store_crop_in_memory(self.current)
            self._save_current_def_data()
        self._save_crop_memory()
        self.root.destroy()

    def on_select_listbox(self, event):
        sel = self.listbox.curselection()
        if not sel:
            return
        # 切り替え前の画像の定義データ入力欄の内容を保存してから切り替える
        self._save_current_def_data()

        entry = self.entries[sel[0]]
        self.current = entry
        self._load_def_data_into_fields(entry)

        self.scale = min(CANVAS_MAX / entry.w, CANVAS_MAX / entry.h)
        self.canvas.config(width=entry.w * self.scale, height=entry.h * self.scale)

        disp = entry.image.resize((max(1, round(entry.w * self.scale)),
                                    max(1, round(entry.h * self.scale))), Image.NEAREST)
        self.tk_image = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.tk_image, tags="bg")

        self._redraw_selection()
        self.update_preview()

    def reset_current_selection(self):
        if self.current is None:
            return
        e = self.current
        crop = ImageEntry.default_crop_for_aspect(e.w, e.h, self.aspect)
        e.sel_x, e.sel_y, e.sel_w, e.sel_h = crop["x"], crop["y"], crop["w"], crop["h"]
        self._redraw_selection()
        self.update_preview()
        self._commit_crop_to_memory(e)

    def apply_to_all(self):
        if self.current is None or not self.entries:
            return
        src = self.current
        fx = src.sel_x / src.w
        fy = src.sel_y / src.h
        fw = src.sel_w / src.w
        fh = src.sel_h / src.h
        for e in self.entries:
            e.sel_x = fx * e.w
            e.sel_y = fy * e.h
            e.sel_w = fw * e.w
            e.sel_h = fh * e.h
            self._clamp_entry(e)
            self._store_crop_in_memory(e)  # ディスクへの書き込みはループ後にまとめて1回
        self._save_crop_memory()
        self._redraw_selection()
        self.update_preview()
        self.status.config(text="現在の切り出し範囲(相対位置)を全画像に適用しました")

    def _redraw_selection(self):
        if self.current is None:
            return
        e = self.current
        self.canvas.delete("sel")
        x0 = e.sel_x * self.scale
        y0 = e.sel_y * self.scale
        x1 = (e.sel_x + e.sel_w) * self.scale
        y1 = (e.sel_y + e.sel_h) * self.scale
        self.canvas.create_rectangle(x0, y0, x1, y1, outline="#00ff88", width=2, tags="sel")
        # 4隅すべてにリサイズハンドルを表示(どの角からでも自由に切り出せる)
        for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            self.canvas.create_rectangle(cx - HANDLE_SIZE / 2, cy - HANDLE_SIZE / 2,
                                          cx + HANDLE_SIZE / 2, cy + HANDLE_SIZE / 2,
                                          fill="#00ff88", outline="", tags="sel")

    def _clamp_entry(self, e):
        # アスペクト比は常に現在のプリセットに固定する
        e.sel_h = e.sel_w / self.aspect
        e.sel_w = max(4, min(e.sel_w, e.w))
        e.sel_h = max(4, min(e.sel_h, e.h))
        e.sel_x = max(0, min(e.sel_x, e.w - e.sel_w))
        e.sel_y = max(0, min(e.sel_y, e.h - e.sel_h))

    def _hit_corner(self, event, e):
        """クリック位置がどの角のハンドル付近かを判定して 'tl'/'tr'/'bl'/'br' を返す(該当なしはNone)"""
        x0 = e.sel_x * self.scale
        y0 = e.sel_y * self.scale
        x1 = (e.sel_x + e.sel_w) * self.scale
        y1 = (e.sel_y + e.sel_h) * self.scale
        margin = HANDLE_SIZE
        corners = {
            "tl": (x0, y0),
            "tr": (x1, y0),
            "bl": (x0, y1),
            "br": (x1, y1),
        }
        for name, (cx, cy) in corners.items():
            if abs(event.x - cx) <= margin and abs(event.y - cy) <= margin:
                return name
        return None

    def on_press(self, event):
        self.canvas.focus_set()
        if self.current is None:
            return
        e = self.current
        corner = self._hit_corner(event, e)
        if corner is not None:
            self.drag_mode = "resize"
            self.drag_corner = corner
            # ドラッグする角と反対側の角(画像座標系)を固定アンカーにする
            anchor_map = {
                "br": (e.sel_x, e.sel_y),
                "tl": (e.sel_x + e.sel_w, e.sel_y + e.sel_h),
                "tr": (e.sel_x, e.sel_y + e.sel_h),
                "bl": (e.sel_x + e.sel_w, e.sel_y),
            }
            self.resize_anchor = anchor_map[corner]
        else:
            x0 = e.sel_x * self.scale
            y0 = e.sel_y * self.scale
            x1 = (e.sel_x + e.sel_w) * self.scale
            y1 = (e.sel_y + e.sel_h) * self.scale
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.drag_mode = "move"
            else:
                self.drag_mode = None
                return
        self.drag_start = (event.x, event.y)
        self.sel_start = (e.sel_x, e.sel_y, e.sel_w, e.sel_h)

    def on_drag(self, event):
        if self.drag_mode is None or self.current is None:
            return
        e = self.current
        sx, sy, sw, sh = self.sel_start

        if self.drag_mode == "move":
            dx = (event.x - self.drag_start[0]) / self.scale
            dy = (event.y - self.drag_start[1]) / self.scale
            e.sel_x = sx + dx
            e.sel_y = sy + dy

        elif self.drag_mode == "resize":
            anchor_x, anchor_y = self.resize_anchor
            # 現在のマウス位置を画像座標に変換(画像範囲内にクランプ)
            mx = max(0.0, min(event.x / self.scale, e.w))
            my = max(0.0, min(event.y / self.scale, e.h))
            dx = mx - anchor_x
            dy = my - anchor_y

            # dx / dy(アスペクト比換算)のうち大きい方を基準に、アンカーからの符号を保ったまま
            # 現在のプリセットの縦横比を維持する(常にアスペクト比固定)
            mag_w = max(abs(dx), abs(dy) * self.aspect)
            mag_w = max(mag_w, 1.0)
            w = mag_w
            h = w / self.aspect
            sign_x = 1 if dx >= 0 else -1
            sign_y = 1 if dy >= 0 else -1
            e.sel_x = anchor_x if sign_x > 0 else anchor_x - w
            e.sel_y = anchor_y if sign_y > 0 else anchor_y - h
            e.sel_w = w
            e.sel_h = h

        self._clamp_entry(e)
        self._redraw_selection()

    def on_release(self, event):
        if self.drag_mode is not None and self.current is not None:
            self._commit_crop_to_memory(self.current)
        self.drag_mode = None
        self.update_preview()

    def _make_output_image(self, entry):
        box = (
            round(entry.sel_x),
            round(entry.sel_y),
            round(entry.sel_x + entry.sel_w),
            round(entry.sel_y + entry.sel_h),
        )
        cropped_rgba = entry.image.crop(box)  # RGBA のまま(アルファ情報を保持)

        # 透過部分に元データのゴミ色が残っていることがあるため、
        # アルファチャンネルをマスクにして指定背景色の上に正しく合成する
        try:
            bg_rgb = ImageColor.getrgb(self.bg_color.get())
        except ValueError:
            bg_rgb = (255, 255, 255)
        background = Image.new("RGB", cropped_rgba.size, bg_rgb)
        alpha = cropped_rgba.split()[3] if cropped_rgba.mode == "RGBA" else None
        background.paste(cropped_rgba.convert("RGB"), mask=alpha)
        cropped = background

        resized = cropped.resize((self.out_w, self.out_h), Image.LANCZOS)

        mode = self.color_mode.get()
        if mode == "L":
            resized = resized.convert("L")
        elif mode == "P":
            resized = resized.convert("P", palette=Image.ADAPTIVE, colors=256)
        return resized

    def update_preview(self):
        if self.current is None:
            return
        out = self._make_output_image(self.current)
        disp = out.convert("RGB")  # 拡大せず実寸(out_w x out_h px)のまま表示する
        self.preview_tk = ImageTk.PhotoImage(disp)
        self.preview_canvas.delete("all")
        # キャンバスは常に最大サイズで固定なので、中央に配置する
        cx = self.preview_canvas_w / 2
        cy = self.preview_canvas_h / 2
        self.preview_canvas.create_image(cx, cy, anchor="center", image=self.preview_tk)

    def _toggle_naming(self):
        state = ["!disabled"] if self.naming_mode.get() == "sequential" else ["disabled"]
        for widget in (self.entry_prefix, self.entry_start, self.entry_digits):
            widget.state(state)
        self._toggle_txt_controls()

    def _toggle_txt_controls(self):
        # 定義テキスト生成は「連番出力」モードのときのみ有効
        sequential = self.naming_mode.get() == "sequential"
        enabled = sequential and self.export_txt.get()
        state = ["!disabled"] if enabled else ["disabled"]
        self.entry_txt_filename.state(state)

    def _entry_field_value(self, entry, key, default=None):
        if default is None:
            default = self.FIELD_DEFAULTS[key]
        v = entry.def_data.get(key, "")
        v = v.strip() if v else ""
        return v if v else default

    def _generate_leader_lines(self, entries, stems):
        """Name;ID;Country;...;x 形式の行リストを生成(連番出力時のみ呼ばれる)
        各画像ごとに記憶された定義データ(def_data)を使う"""
        lines = []
        for i, (e, stem) in enumerate(zip(entries, stems)):
            name = self._entry_field_value(e, "name", default=os.path.splitext(e.name)[0])
            image_id = self.name_start.get() + i  # 出力画像番号(素の連番)
            fields = [
                name,
                str(image_id),
                self._entry_field_value(e, "country"),
                self._entry_field_value(e, "rank3"),
                self._entry_field_value(e, "rank2"),
                self._entry_field_value(e, "rank1"),
                self._entry_field_value(e, "rank0"),
                self._entry_field_value(e, "ideal_rank"),
                self._entry_field_value(e, "max_skill"),
                self._entry_field_value(e, "traits"),
                self._entry_field_value(e, "skill"),
                self._entry_field_value(e, "experience"),
                self._entry_field_value(e, "loyalty"),
                self._entry_field_value(e, "type"),
                stem,  # 接頭辞付きの画像番号 (Picture)
                self._entry_field_value(e, "start_year"),
                self._entry_field_value(e, "end_year"),
                "x",
            ]
            lines.append(";".join(fields))
        return lines

    def _generate_filenames(self):
        """出力ファイル名(拡張子なし)のリストを、エントリと同じ順序で返す"""
        if self.naming_mode.get() == "original":
            return [os.path.splitext(e.name)[0] for e in self.entries]

        prefix = self.name_prefix.get()
        try:
            start = int(self.name_start.get())
        except (ValueError, tk.TclError):
            start = 1
        try:
            digits = int(self.name_digits.get())
        except (ValueError, tk.TclError):
            digits = 0

        names = []
        for i in range(len(self.entries)):
            num = start + i
            num_str = str(num).zfill(digits) if digits > 0 else str(num)
            names.append(f"{prefix}{num_str}")
        return names

    def choose_out_dir(self):
        d = filedialog.askdirectory()
        if d:
            self.out_dir.set(d)

    def _ask_overwrite_choice(self, conflict_names):
        """既存ファイルとの衝突がある場合に「上書き/スキップして続行/キャンセル」を尋ねる。
        戻り値は 'overwrite' / 'skip' / 'cancel'"""
        dialog = tk.Toplevel(self.root)
        dialog.title("ファイルの上書き確認")
        dialog.transient(self.root)
        dialog.grab_set()
        result = {"choice": "cancel"}

        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)

        n = len(conflict_names)
        preview = "\n".join(conflict_names[:8])
        if n > 8:
            preview += f"\n... 他 {n - 8} 件"
        ttk.Label(frame, text=f"出力先に同名のファイルが {n} 件あります。どうしますか?",
                  wraplength=320).pack(anchor="w")
        ttk.Label(frame, text=preview, foreground="#666666", justify="left").pack(
            anchor="w", pady=(6, 10))

        btn_frame = ttk.Frame(frame)
        btn_frame.pack(fill=tk.X)

        def choose(c):
            result["choice"] = c
            dialog.destroy()

        ttk.Button(btn_frame, text="上書きする", command=lambda: choose("overwrite")).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        ttk.Button(btn_frame, text="スキップして続行", command=lambda: choose("skip")).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=4)
        ttk.Button(btn_frame, text="キャンセル", command=lambda: choose("cancel")).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))

        dialog.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
        self.root.wait_window(dialog)
        return result["choice"]

    def _write_leader_txt(self, out_dir, stems):
        """定義テキストを生成して書き出す(呼び出し元でファイル名・パスを決めてから使う)"""
        lines = self._generate_leader_lines(self.entries, stems)
        txt_name = self.txt_filename.get().strip() or "leaders.txt"
        txt_path = os.path.join(out_dir, txt_name)
        with open(txt_path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("\n".join(lines) + "\n")
        return txt_path

    def export_text_only(self):
        """BMPは出力せず、定義テキストファイルだけを書き出す"""
        if not self.entries:
            messagebox.showwarning("警告", "画像が読み込まれていません")
            return
        if self.naming_mode.get() != "sequential":
            messagebox.showwarning("警告", "定義テキストの生成には「連番で出力」を選択してください")
            return
        self._save_current_def_data()  # 編集中の画像の定義データ入力欄を確定させておく
        out_dir = self.out_dir.get().strip()
        if not out_dir:
            messagebox.showwarning("警告", "出力フォルダを指定してください")
            return
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as ex:
            messagebox.showerror("エラー", f"出力フォルダを作成できませんでした: {ex}")
            return

        try:
            stems = self._generate_filenames()
        except Exception as ex:
            messagebox.showerror("エラー", f"ファイル名の生成に失敗しました: {ex}")
            return

        txt_name = self.txt_filename.get().strip() or "leaders.txt"
        txt_path = os.path.join(out_dir, txt_name)
        if os.path.exists(txt_path):
            choice = self._ask_overwrite_choice([txt_name])
            if choice == "cancel":
                return
            if choice == "skip":
                messagebox.showinfo("スキップしました", f"{txt_name} は既に存在するため書き出しをスキップしました")
                return

        try:
            self._write_leader_txt(out_dir, stems)
        except Exception as ex:
            messagebox.showerror("エラー", f"定義テキストの生成に失敗しました: {ex}")
            return

        msg = f"定義テキストを書き出しました: {txt_path}"
        messagebox.showinfo("完了", msg)
        self.status.config(text=msg)

    def batch_save(self):
        if not self.entries:
            messagebox.showwarning("警告", "画像が読み込まれていません")
            return
        self._save_current_def_data()  # 編集中の画像の定義データ入力欄を確定させておく
        out_dir = self.out_dir.get().strip()
        if not out_dir:
            messagebox.showwarning("警告", "出力フォルダを指定してください")
            return
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as ex:
            messagebox.showerror("エラー", f"出力フォルダを作成できませんでした: {ex}")
            return

        try:
            stems = self._generate_filenames()
        except Exception as ex:
            messagebox.showerror("エラー", f"ファイル名の生成に失敗しました: {ex}")
            return

        want_txt = self.naming_mode.get() == "sequential" and self.export_txt.get()
        txt_name = self.txt_filename.get().strip() or "leaders.txt"
        txt_path = os.path.join(out_dir, txt_name)

        # 出力先に既に存在するファイル(BMP + 定義テキスト)を洗い出す
        bmp_paths = [os.path.join(out_dir, f"{stem}.bmp") for stem in stems]
        existing = [p for p in bmp_paths if os.path.exists(p)]
        txt_exists = want_txt and os.path.exists(txt_path)
        if txt_exists:
            existing.append(txt_path)

        overwrite_mode = "overwrite"  # デフォルト(衝突が無ければそのまま全書き出し)
        if existing:
            names = [os.path.basename(p) for p in existing]
            overwrite_mode = self._ask_overwrite_choice(names)
            if overwrite_mode == "cancel":
                return

        errors = []
        count = 0
        skipped = 0
        for e, stem, out_path in zip(self.entries, stems, bmp_paths):
            if overwrite_mode == "skip" and os.path.exists(out_path):
                skipped += 1
                continue
            try:
                out = self._make_output_image(e)
                out.save(out_path, format="BMP")
                count += 1
            except Exception as ex:
                errors.append(f"{e.name} -> {os.path.basename(out_path)}: {ex}")

        msg = f"{count} / {len(self.entries)} 枚を保存しました。\n出力先: {out_dir}"
        if skipped:
            msg += f"\n(既存ファイルのため {skipped} 枚をスキップ)"

        # 定義テキストの書き出し(存在していてスキップが選ばれた場合は書き直さない。
        # 存在していなければ、上書き/スキップどちらを選んでいても書き出す)
        if want_txt:
            if overwrite_mode == "skip" and txt_exists:
                msg += f"\n定義テキストは既存のためスキップしました: {txt_path}"
            else:
                try:
                    self._write_leader_txt(out_dir, stems)
                    msg += f"\n定義テキストも生成しました: {txt_path}"
                except Exception as ex:
                    msg += f"\n\n定義テキストの生成に失敗しました: {ex}"

        if errors:
            msg += "\n\n以下でエラー:\n" + "\n".join(errors)
            messagebox.showwarning("一括保存完了(一部エラー)", msg)
        else:
            messagebox.showinfo("一括保存完了", msg)
        self.status.config(text=msg.splitlines()[0])


def main():
    if DND_AVAILABLE:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    app = BatchCropperApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
