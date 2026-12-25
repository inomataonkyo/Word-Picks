import ctypes
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from difflib import SequenceMatcher, get_close_matches
from pathlib import Path

from qt_compat import *

from sfx_engine import (
    DEFAULT_BASE_DICT, LOW_WEIGHT_NOISE_WORDS, IndexBuilder, consonant_skeleton, english_to_pseudo_kana, create_demo_index,
    get_japanese_reading, japanese_to_romaji_list, kana_to_romaji_variants,
    resolve_storage_dir, sync_gossip_dictionaries, to_katakana
)
from ui_theme import FlowLayout, RichTagChip, get_stylesheet, make_vector_icon
from voice_engine import VoiceWorker, is_voice_available, detect_voice_backend

# ==========================================
# 定数・設定値（パス・UI寸法・DAW定義）
# ==========================================
if getattr(sys, "frozen", False) and sys.platform == "darwin" and str(Path(sys.executable).resolve()).startswith("/Volumes/"):
    _app_b = next((p for p in Path(sys.executable).resolve().parents if p.suffix == ".app"), None)
    if _app_b:
        _target_b = _app_b.parent / "Word Picks (Portable).app"
        if _app_b.name != "Word Picks (Portable).app" and not _target_b.exists():
            try:
                _app_b.rename(_target_b)
                _app_b = _target_b
            except Exception:
                pass
        subprocess.run(["dot_clean", "-m", str(_app_b)], capture_output=True)
        _pl_p = _app_b / "Contents/Info.plist"
        _port_icns = _app_b / "Contents/Resources/WordPicks_Portable.icns"
        if _pl_p.exists() and _port_icns.exists():
            import plistlib
            with open(_pl_p, "rb") as _f:
                _pl = plistlib.load(_f)
            if (
                _pl.get("CFBundleIconFile") != "WordPicks_Portable.icns"
                or _pl.get("CFBundleIdentifier") != "com.ikonlab.wordpicks.portable"
                or _pl.get("CFBundleDisplayName") != "Word Picks (Portable)"
            ):
                _pl["CFBundleIconFile"] = "WordPicks_Portable.icns"
                _pl["CFBundleIdentifier"] = "com.ikonlab.wordpicks.portable"
                _pl["CFBundleDisplayName"] = "Word Picks (Portable)"
                _pl["CFBundleName"] = "Word Picks (Portable)"
                with open(_pl_p, "wb") as _f:
                    plistlib.dump(_pl, _f)
                subprocess.run(["xattr", "-cr", str(_app_b)], capture_output=True)
                subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(_app_b)], capture_output=True)
                subprocess.run(["touch", str(_app_b)], capture_output=True)
                subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister", "-f", str(_app_b)], capture_output=True)
                _as_path = str(_app_b).replace('\\', '\\\\').replace('"', '\\"')
                _as_cmd = f'delay 0.8\ntell application "Finder" to open POSIX file "{_as_path}"'
                subprocess.Popen(
                    ["osascript", "-e", _as_cmd],
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(0.2)
                os._exit(0)

STORAGE_DIR = resolve_storage_dir()
DB_DIR = STORAGE_DIR / "databases"
LEGACY_INDEX_FILE = STORAGE_DIR / "sfx_index.json"
INDEX_FILE = DB_DIR / "default.json"
BASE_DICT_FILE = STORAGE_DIR / "base_dict.json"
_BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
_DEV_DICT_CANDIDATE = _BUNDLE_DIR / "base_dict.json"
DEV_REPO_DIR = Path("/Volumes/iKonLab_SFX_Hub/Dev/iKonLab_SoundPick")
APP_VERSION = "1.1.0"
DEFAULT_GITHUB_REPO = "inomataonkyo/Word-Picks"
if _DEV_DICT_CANDIDATE.exists():
    if not BASE_DICT_FILE.exists() or _DEV_DICT_CANDIDATE.stat().st_mtime > BASE_DICT_FILE.stat().st_mtime:
        try:
            BASE_DICT_FILE.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_DEV_DICT_CANDIDATE, BASE_DICT_FILE)
        except Exception:
            pass
SHARED_DICT_FILE = STORAGE_DIR / "shared_dict.json"
USER_DICT_FILE = STORAGE_DIR / "user_custom.json"

MAC_SYS_SOUND_DIR = "/System/Library/Components/CoreAudio.component/Contents/SharedSupport/SystemSounds/system"
MAC_FALLBACK_SOUND_DIR = "/System/Library/Sounds"

APP_ORG_NAME = "iKonLab"
APP_NAME = "Word Picks"
ACCENT_BLUE = "#4AA3F0"
GOSSIP_SYNC_INTERVAL_MS = 10000
IME_TAB_POLL_INTERVAL_MS = 40
MIC_FORCE_TIMEOUT_MS = 8500
MAX_HISTORY_ITEMS = 40
MAX_CO_ITEMS = 60

DAW_STYLES = {
    "SM": ("#EAB308", "#1E2229"),
    "REAPER": ("#16A34A", "#FFFFFF"),
    "PT": ("#7C3AED", "#FFFFFF"),
    "Soundly": ("#1F7A7C", "#FFFFFF"),
}
DAW_DISPLAY_NAMES = {"SM": "Soundminer", "REAPER": "REAPER", "PT": "Pro Tools", "Soundly": "Soundly"}
DEFAULT_SCOPE_MAP = {"SM": (True, False), "REAPER": (True, True), "PT_WS": (True, False), "Soundly": (True, True)}

def apply_soft_shadow(widget: QWidget, dark: bool = False):
    """ボタンやチップに立体感を与える控えめなドロップシャドウを適用する"""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(7)
    eff.setOffset(0, 2)
    eff.setColor(QColor(0, 0, 0, 85 if dark else 45))
    widget.setGraphicsEffect(eff)

def format_key_event(key: int, mods) -> str:
    """Qtのキー入力イベントを '⌘+S' のような人間が読める表記へ変換する"""
    if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_unknown):
        return ""
    parts = []
    if mods & Qt.ControlModifier: parts.append("⌘")
    if mods & Qt.MetaModifier: parts.append("Ctrl")
    if mods & Qt.AltModifier: parts.append("⌥")
    if mods & Qt.ShiftModifier: parts.append("⇧")
    if key in (Qt.Key_Return, Qt.Key_Enter): k_str = "Return"
    elif key == Qt.Key_Space: k_str = "Space"
    else: k_str = QKeySequence(key).toString()
    return "+".join(parts + [k_str]) if k_str else ""

try:
    import pykakasi as _pykakasi
    _KKS_INST = _pykakasi.kakasi()
except Exception:
    _KKS_INST = None

_KANJI_ROM_CACHE = {}

def _macos_kanji_to_romaji(text: str) -> str:
    if not text or text.isascii():
        return ""
    if text in _KANJI_ROM_CACHE:
        return _KANJI_ROM_CACHE[text]
    res = ""
    if _KKS_INST is not None:
        try:
            res = re.sub(r'[^a-z0-9]', '', "".join(item.get("hepburn", "") for item in _KKS_INST.convert(text)).lower())
        except Exception:
            pass
    _KANJI_ROM_CACHE[text] = res
    return res

import threading as _bg_threading

class _AsyncBridge(QObject):
    ready = Signal(int, str, list, list)

class SuggestWorker:
    def __init__(self, app_ref, req_id: int, raw_q: str, sel_tokens: list):
        self.app_ref = app_ref
        self.req_id = req_id
        self.raw_q = raw_q
        self.sel_tokens = sel_tokens
        self._running = False
        if not hasattr(app_ref, "_async_bridge"):
            app_ref._async_bridge = _AsyncBridge(app_ref)
            app_ref._async_bridge.ready.connect(app_ref._on_async_suggestions_ready)

    def isRunning(self) -> bool:
        return self._running

    def start(self):
        self._running = True
        t = _bg_threading.Thread(target=self._run_bg, daemon=True)
        t.start()

    def _run_bg(self):
        try:
            _seed_q = self.raw_q if self.raw_q else (self.sel_tokens[-1] if self.sel_tokens else '')
            cands = self.app_ref._find_candidates(_seed_q) if _seed_q else []
            seeds = list(self.sel_tokens)
            if not seeds and cands:
                seeds = [c[0] for c in cands[:2]]
            cooc = self.app_ref._get_cooccurrence_items(seeds) if (seeds and (self.sel_tokens or len(self.raw_q) >= 2 or (len(self.raw_q) == 1 and not self.raw_q.isascii()))) else []
            self.app_ref._async_bridge.ready.emit(self.req_id, self.raw_q, cands, cooc)
        except Exception:
            pass
        finally:
            self._running = False


class _NoopSignal:
    def connect(self, *_a, **_kw):
        pass
    def emit(self, *_a, **_kw):
        pass

def PredictiveLineEdit(parent=None) -> QLineEdit:
    """macOS日本語IME (Kotoeri) と libshiboken6 6.10 の仮想メソッド競合を完全回避する純正QLineEdit"""
    le = QLineEdit(parent)
    le.ghost_suffix = ""
    le.correction_hint = ""
    le.preedit_str = ""
    le.tabPressed = _NoopSignal()
    le.preeditChanged = _NoopSignal()
    le.set_hints = lambda suffix, correction: (
        setattr(le, "ghost_suffix", suffix),
        setattr(le, "correction_hint", correction),
    )
    return le


class LinkWordDialog(QDialog):
    """2つの単語を双方向に紐付けて学習辞書へ登録するダイアログ"""

    def __init__(self, parent, seed_text: str = ""):
        super().__init__(parent)
        self.setWindowTitle("+ Link Word（単語紐付け）")
        self.setFixedWidth(360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        desc = QLabel("紐付けたい2つの単語を入力してください（Tabで隣へ移動・Enterで登録）")
        desc.setStyleSheet("font-size: 11px; color: #7B8494;")
        desc.setWordWrap(True)
        lay.addWidget(desc)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.inp_left = QLineEdit(seed_text)
        self.inp_left.setPlaceholderText("例: punch / ドア")
        self.inp_left.setMinimumHeight(32)
        arrow = QLabel("⇔")
        arrow.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {ACCENT_BLUE};")
        self.inp_right = QLineEdit()
        self.inp_right.setPlaceholderText("例: 殴る / face")
        self.inp_right.setMinimumHeight(32)
        row.addWidget(self.inp_left, 1)
        row.addWidget(arrow)
        row.addWidget(self.inp_right, 1)
        lay.addLayout(row)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("紐付け登録 (Enter)")
        ok_btn.setObjectName("ActionBtn")
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("キャンセル")
        cancel_btn.setObjectName("SubBtn")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        lay.addLayout(btn_row)
        self.inp_left.returnPressed.connect(self._on_enter)
        self.inp_right.returnPressed.connect(self.accept)
        (self.inp_right if seed_text else self.inp_left).setFocus()

    def _on_enter(self):
        if not self.inp_right.text().strip():
            self.inp_right.setFocus()
        else:
            self.accept()

class ShortcutCaptureEdit(QLineEdit):
    """ショートカットキー入力をキャプチャして文字列表記にする入力欄"""

    def __init__(self, current_sc: str, allow_double_mod: bool = False, parent=None):
        super().__init__(current_sc, parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(30)
        self.setPlaceholderText("ここをクリックしてキーを押す...")
        self.allow_double_mod = allow_double_mod

    def keyPressEvent(self, event):
        sc = format_key_event(event.key(), event.modifiers())
        if sc:
            self.setText(sc)
        event.accept()

class ShortcutDialog(QDialog):
    """音声認識ショートカット・自動送信キー・無音タイムアウト・効果音音量の設定ダイアログ"""

    def __init__(self, parent, voice_sc: str, send_sc: str):
        super().__init__(parent)
        self.setWindowTitle("音声・ショートカット設定")
        self.setFixedWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        desc = QLabel("枠をクリックして割り当てたいキー組み合わせを押してください。")
        desc.setStyleSheet("font-size: 11px; color: #7B8494;")
        lay.addWidget(desc)

        v_lbl = QLabel("① 音声認識（マイク ON / OFF）")
        v_lbl.setStyleSheet("font-weight: bold;")
        lay.addWidget(v_lbl)
        v_row = QHBoxLayout()
        self.voice_edit = ShortcutCaptureEdit(voice_sc, allow_double_mod=True)
        v_row.addWidget(self.voice_edit, 1)
        for txt in ("Ctrl ×2", "Option ×2"):
            b = QPushButton(txt)
            b.setObjectName("SubBtn")
            b.clicked.connect(lambda checked=False, t=txt: self.voice_edit.setText(t))
            v_row.addWidget(b)
        lay.addLayout(v_row)

        s_lbl = QLabel("② 自動送信 / コピー実行")
        s_lbl.setStyleSheet("font-weight: bold;")
        lay.addWidget(s_lbl)
        s_row = QHBoxLayout()
        self.send_edit = ShortcutCaptureEdit(send_sc, allow_double_mod=False)
        s_row.addWidget(self.send_edit, 1)
        b_cmds = QPushButton("Return (規定)")
        b_cmds.setObjectName("SubBtn")
        b_cmds.clicked.connect(lambda: self.send_edit.setText("Return"))
        s_row.addWidget(b_cmds)
        lay.addLayout(s_row)

        t_lbl = QLabel("③ 音声入力の無音タイムアウト（秒）")
        t_lbl.setStyleSheet("font-weight: bold;")
        lay.addWidget(t_lbl)
        t_row = QHBoxLayout()
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(1.0, 15.0)
        self.timeout_spin.setSingleStep(0.5)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setValue(getattr(parent, "voice_timeout", 3.0))
        t_row.addWidget(self.timeout_spin, 1)
        b_t3 = QPushButton("3.0秒 (規定)")
        b_t3.setObjectName("SubBtn")
        b_t3.clicked.connect(lambda: self.timeout_spin.setValue(3.0))
        t_row.addWidget(b_t3)
        lay.addLayout(t_row)

        v_cue_lbl = QLabel("④ マイク効果音の音量（0〜10）")
        v_cue_lbl.setStyleSheet("font-weight: bold;")
        lay.addWidget(v_cue_lbl)
        cue_row = QHBoxLayout()
        cur_vol = getattr(parent, "mic_cue_volume", 4)
        self.cue_slider = QSlider(Qt.Horizontal)
        self.cue_slider.setRange(0, 10)
        self.cue_slider.setValue(cur_vol)
        self.cue_val_lbl = QLabel(f"{cur_vol}{' (消音)' if cur_vol == 0 else ''}")
        self.cue_val_lbl.setMinimumWidth(54)

        def _on_cue_slide(v):
            parent.mic_cue_volume = v
            parent.settings.setValue("mic_cue_volume", v)
            self.cue_val_lbl.setText(f"{v}{' (消音)' if v == 0 else ''}")

        self.cue_slider.valueChanged.connect(_on_cue_slide)
        self.cue_slider.sliderReleased.connect(lambda: parent._play_mic_cue(True))
        b_v4 = QPushButton("4 (規定)")
        b_v4.setObjectName("SubBtn")
        b_v4.clicked.connect(lambda: (self.cue_slider.setValue(4), parent._play_mic_cue(True)))
        cue_row.addWidget(self.cue_slider, 1)
        cue_row.addWidget(self.cue_val_lbl)
        cue_row.addWidget(b_v4)
        lay.addLayout(cue_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_b = QPushButton("キャンセル")
        cancel_b.setObjectName("SubBtn")
        cancel_b.clicked.connect(self.reject)
        ok_b = QPushButton("保存する")
        ok_b.setObjectName("ActionBtn")
        ok_b.clicked.connect(self.accept)
        btn_row.addWidget(cancel_b)
        btn_row.addWidget(ok_b)
        lay.addLayout(btn_row)

class IndexWorker(QThread):
    progress = Signal(str)
    finished_ok = Signal(str)

    def __init__(self, target_path: str, include_wav_meta: bool = True, target_db_path: Path = None, db_name: str = "", create_new: bool = False):
        super().__init__()
        self.target_path = Path(target_path)
        self.include_wav_meta = include_wav_meta
        self.target_db_path = Path(target_db_path) if target_db_path else INDEX_FILE
        self.db_name = db_name
        self.create_new = create_new

    def run(self):
        self.target_db_path.parent.mkdir(parents=True, exist_ok=True)
        existing = None if self.create_new else (self.target_db_path if self.target_db_path.exists() else None)
        builder = IndexBuilder(existing_index_path=existing)
        if self.target_path.is_file():
            self.progress.emit("TSVを追加解析中...")
            builder.parse_soundminer_tsv(self.target_path, lambda c: self.progress.emit(f"TSV解析中 ({c:,}件)"))
        elif self.target_path.is_dir():
            self.progress.emit("フォルダを追加スキャン中...")
            builder.parse_audio_folder(str(self.target_path), self.include_wav_meta, lambda c: self.progress.emit(f"解析中 ({c:,}件)"))
        builder.export_index(self.target_db_path)
        if self.db_name:
            try:
                d = json.loads(self.target_db_path.read_text(encoding="utf-8"))
                d["_db_meta"] = {"id": self.target_db_path.stem, "name": self.db_name}
                self.target_db_path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        self.finished_ok.emit(f"追加完了: {self.target_path.name} (総数 {len(builder.seen_ids):,}音)")

class FavoriteChip(QPushButton):
    def __init__(self, token: str, display_text: str = None, dark: bool = False, parent=None, hint_str: str = "", count_str: str = ""):
        super().__init__(parent)
        self.token = token
        base_px = max(12, self.fontMetrics().height() - 3)
        w_px = int(round(base_px * 1.16))
        h_px = int(round(base_px * 0.92))
        pad_x = max(8, int(round(base_px * 0.65)))
        gap = max(3, int(round(base_px * 0.25)))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(pad_x, 0, pad_x, 0)
        lay.setSpacing(gap)
        lay.addStretch()

        self.lbl_word = QLabel(display_text or token)
        self.lbl_word.setObjectName("ChipWord")
        self.lbl_word.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.lbl_word.setStyleSheet(f"background: transparent; border: none; font-weight: 600;")
        lay.addWidget(self.lbl_word)

        if hint_str:
            is_d = bool(dark or getattr(self.window(), "dark_mode", False) if self.window() else dark)
            hint_col = "#CBD5E1" if is_d else "#5A6577"
            self.lbl_hint = QLabel(hint_str)
            self.lbl_hint.setObjectName("ChipHint")
            self.lbl_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.lbl_hint.setStyleSheet(f"background: transparent; border: none; color: {hint_col};")
            lay.addWidget(self.lbl_hint)

        if count_str:
            cnt_col = "#F87171" if dark else "#DC2626"
            self.lbl_cnt = QLabel(count_str)
            self.lbl_cnt.setObjectName("ChipCount")
            self.lbl_cnt.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.lbl_cnt.setStyleSheet(f"background: transparent; border: none; font-weight: bold; color: {cnt_col};")
            lay.addWidget(self.lbl_cnt)

        lay.addStretch()
        self.setObjectName("TagChip")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("左クリック: 検索ワードに追加 / ドラッグ: 並び替え / 右クリック: 削除")
        apply_soft_shadow(self, dark)
        self._drag_start = None

    def sizeHint(self):
        fm = self.fontMetrics()
        base_px = max(12, fm.height() - 3)
        pad_x = max(8, int(round(base_px * 0.65)))
        gap = max(3, int(round(base_px * 0.25)))
        w_w = int(fm.horizontalAdvance(self.lbl_word.text()) * 1.18)
        h_w = (int(fm.horizontalAdvance(self.lbl_hint.text()) * 0.94) + gap) if hasattr(self, "lbl_hint") else 0
        c_w = (fm.horizontalAdvance(self.lbl_cnt.text()) + gap) if hasattr(self, "lbl_cnt") else 0
        return QSize(w_w + h_w + c_w + pad_x * 2 + 4, fm.height() + max(10, int(round(base_px * 0.85))))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_start is not None and (event.buttons() & Qt.LeftButton):
            if (event.position().toPoint() - self._drag_start).manhattanLength() >= 6:
                self._drag_start = None
                self.setDown(False)
                drag = QDrag(self)
                mime = QMimeData()
                mime.setText(self.word_text)
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                drag.exec(Qt.MoveAction)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_start = None
        super().mouseReleaseEvent(event)

class FavoriteListContainer(QWidget):
    """お気に入りチップのドロップ位置を計算し、ブルーの挿入ガイド線を描画するコンテナ"""
    reordered = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drop_line_y = None

    def _calc_drop_pos(self, y: int) -> tuple:
        lay = self.layout()
        chips = [lay.itemAt(i).widget() for i in range(lay.count()) if isinstance(lay.itemAt(i).widget(), FavoriteChip)]
        if not chips:
            return 0, 4
        target_idx = 0
        for c in chips:
            if y > c.geometry().center().y():
                target_idx += 1
        if target_idx == 0:
            line_y = max(2, chips[0].geometry().top() - 2)
        elif target_idx >= len(chips):
            line_y = chips[-1].geometry().bottom() + 2
        else:
            line_y = (chips[target_idx - 1].geometry().bottom() + chips[target_idx].geometry().top()) // 2
        return target_idx, line_y

    def dragEnterEvent(self, event):
        if event.mimeData().hasText() and isinstance(event.source(), FavoriteChip):
            _, self._drop_line_y = self._calc_drop_pos(event.position().toPoint().y())
            self.update()
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasText() and isinstance(event.source(), FavoriteChip):
            _, self._drop_line_y = self._calc_drop_pos(event.position().toPoint().y())
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._drop_line_y = None
        self.update()

    def dropEvent(self, event):
        self._drop_line_y = None
        self.update()
        if not (event.mimeData().hasText() and isinstance(event.source(), FavoriteChip)):
            return
        word = event.mimeData().text()
        target_idx, _ = self._calc_drop_pos(event.position().toPoint().y())
        self.reordered.emit(word, target_idx)
        event.acceptProposedAction()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_line_y is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            col = QColor(ACCENT_BLUE)
            p.setPen(col)
            p.setBrush(col)
            y = self._drop_line_y
            p.drawRect(6, y - 1, max(20, self.width() - 16), 2)
            p.drawEllipse(QPoint(6, y), 3, 3)
            p.end()

class SoundPickApp(QMainWindow):
    """iKonLab Word Picks メインウィンドウ"""

    def __init__(self):
        super().__init__()
        self.settings = QSettings(APP_ORG_NAME, APP_NAME)
        self.setAcceptDrops(True)
        self._ensure_files()
        self._load_all_data()
        self._init_state_from_settings()
        self._init_ui()
        self._restore_window_state()
        self._apply_search_scope(self.include_meta, self.include_folder)
        self._apply_theme_and_styles()
        self._apply_pin_state()
        self._update_suggestions("")
        self._refresh_drawer_lists()
        self._setup_timers_and_hooks()
        self._refresh_db_combo()
        _udi = self._ensure_unified_dict()
        QTimer.singleShot(1500, self._prompt_initial_ssd_import)
        QTimer.singleShot(3000, lambda: self._check_github_updates(silent=True))
        if hasattr(self, 'en_to_ja') and isinstance(self.en_to_ja, dict):
            self.en_to_ja.update(_udi.en_to_ja)


    def _init_state_from_settings(self):
        """QSettingsから各種ユーザー設定値を読み込み、初期ランタイム状態を構築する"""
        self.is_pinned = self.settings.value("is_pinned", True, type=bool)
        self.temp_unpinned = False
        self.dark_mode = self.settings.value("dark_mode", False, type=bool)
        self.target_daw = self.settings.value("target_daw", "SM")
        self.pt_mode = self.settings.value("pt_mode", "Import")
        self.action_mode = self.settings.value("action_mode", "PASTE")

        sk = self._current_scope_key()
        self.include_meta, self.include_folder = self._get_saved_scope(sk)
        self.zoom_pct = self.settings.value("zoom_pct", 100, type=int)
        self.drawer_open = self.settings.value("drawer_open", False, type=bool)
        self.drawer_base_w = max(240, int(self.settings.value("drawer_base_w", 240, type=int)))
        self._fav_undo_list = None
        self._fav_redo_list = None
        self.rank_mode = self.settings.value("rank_mode", "FREQ")

        self.enable_predict = self.settings.value("enable_predict", True, type=bool)
        self.enable_spellcheck = self.settings.value("enable_spellcheck", True, type=bool)
        self.voice_shortcut = self.settings.value("voice_shortcut", "Ctrl ×2")
        self.voice_timeout = float(self.settings.value("voice_timeout", 3.0))
        self.mic_cue_volume = int(self.settings.value("mic_cue_volume", 4, type=int))
        self.send_shortcut = self.settings.value("send_shortcut", "Return")

        self.voice_worker = None
        self.is_recording = False
        self._last_mod_tap = ("", 0.0)

        self.precision_pct = self.settings.value("precision_pct", 50, type=int)
        if self.precision_pct not in range(0, 101, 2):
            self.precision_pct = 50
        self.rel_limit = self.settings.value("rel_limit", 25, type=int)
        if not (5 <= self.rel_limit <= 50):
            self.rel_limit = 25

        self.daw_logic = {
            "SM": self.settings.value("logic_SM", "OR"),
            "REAPER": self.settings.value("logic_REAPER", "OR"),
            "PT": "AND",
            "Soundly": self.settings.value("logic_Soundly", "OR"),
        }
        self.selected_tokens = []
        self.active_group_seed = ""
        self._last_search_snapshot = None
        self._initial_manual_query = ""
        self._override_bg_query = ""
        self._override_bg_query = ""
        self._initial_search_snapshot = None
        self._initial_manual_query = ""
        self.chip_buttons = []
        self.chip_tokens = []
        self.focused_chip_idx = -1
        self.last_failed_query = ""
        self.last_failed_time = 0.0
        self.fail_repeat_count = {}

    def _setup_timers_and_hooks(self):
        """イベントフィルタ・SSDゴシップ同期タイマー・macOS IME Tab監視を初期化する"""
        if QApplication.instance() is not None:
            QApplication.instance().installEventFilter(self)
        self.search_input.installEventFilter(self)
        QTimer.singleShot(500, self._run_gossip_sync)
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(self._run_gossip_sync)
        self.sync_timer.start(GOSSIP_SYNC_INTERVAL_MS)

        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self._flash_status("Ready"))

        self._tab_was_down = False
        self._cg_lib = None
        if sys.platform == "darwin":
            try:
                self._cg_lib = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
                self._cg_lib.CGEventSourceKeyState.argtypes = [ctypes.c_uint32, ctypes.c_uint16]
                self._cg_lib.CGEventSourceKeyState.restype = ctypes.c_bool
            except Exception:
                self._cg_lib = None
        self.ime_tab_timer = QTimer(self)
        pass
        self.ime_tab_timer.start(IME_TAB_POLL_INTERVAL_MS)

    def _load_db_catalog(self) -> dict:
        cat_p = DB_DIR / "_catalog.json"
        if cat_p.exists():
            try:
                return json.loads(cat_p.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_db_catalog(self, cat: dict) -> None:
        try:
            DB_DIR.mkdir(parents=True, exist_ok=True)
            (DB_DIR / "_catalog.json").write_text(json.dumps(cat, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _update_db_catalog_entry(self, db_path: Path, data: dict = None) -> tuple[str, int]:
        cat = self._load_db_catalog()
        stem = db_path.stem
        name = "メインライブラリ" if stem == "default" else stem
        cnt = 0
        try:
            d = data if data is not None else json.loads(db_path.read_text(encoding="utf-8"))
            meta = d.get("_db_meta") or {}
            if meta.get("name"):
                name = str(meta["name"])
            cnt = len(d.get("seen_ids") or d.get("files") or {})
        except Exception:
            pass
        cat[stem] = {"name": name, "count": cnt, "mtime": db_path.stat().st_mtime if db_path.exists() else 0}
        self._save_db_catalog(cat)
        return name, cnt

    def _get_active_db_path(self) -> Path:
        DB_DIR.mkdir(parents=True, exist_ok=True)
        if LEGACY_INDEX_FILE.exists() and not (DB_DIR / "default.json").exists():
            try:
                import shutil as _sh_db
                _sh_db.copy2(LEGACY_INDEX_FILE, DB_DIR / "default.json")
            except Exception:
                pass
        db_id = self.settings.value("active_db_id", "default", type=str) or "default"
        cand = DB_DIR / f"{db_id}.json"
        if cand.exists():
            return cand
        existing = sorted(p for p in DB_DIR.glob("*.json") if p.name != "_catalog.json")
        if existing:
            self.settings.setValue("active_db_id", existing[0].stem)
            return existing[0]
        default_p = DB_DIR / "default.json"
        try:
            d = {"_db_meta": {"id": "default", "name": "メインライブラリ"}, "items": []}
            default_p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            self._update_db_catalog_entry(default_p, d)
        except Exception:
            pass
        self.settings.setValue("active_db_id", "default")
        return default_p

    def _list_databases(self):
        self._get_active_db_path()
        cat = self._load_db_catalog()
        cat_dirty = False
        items = []
        for p in sorted(x for x in DB_DIR.glob("*.json") if x.name != "_catalog.json"):
            stem = p.stem
            mtime = p.stat().st_mtime
            entry = cat.get(stem)
            if entry and abs(entry.get("mtime", 0) - mtime) < 0.01:
                name = entry.get("name") or ("メインライブラリ" if stem == "default" else stem)
                cnt = int(entry.get("count", 0))
            else:
                name, cnt = self._update_db_catalog_entry(p)
                cat_dirty = True
            items.append((stem, name, cnt, p))
        if cat_dirty:
            self._save_db_catalog(self._load_db_catalog())
        return items

    def _refresh_db_combo(self):
        if not hasattr(self, "db_combo"):
            return
        active_id = self._get_active_db_path().stem
        dbs = self._list_databases()
        self.db_combo.blockSignals(True)
        self.db_combo.clear()
        sel_idx = 0
        for idx, (db_id, name, cnt, _) in enumerate(dbs):
            label = f"{name} ({cnt:,})" if cnt > 0 else f"{name}"
            self.db_combo.addItem(label, db_id)
            if db_id == active_id:
                sel_idx = idx
        self.db_combo.setCurrentIndex(sel_idx)
        self.db_combo.blockSignals(False)

    def _load_db_fast(self, db_path: Path) -> dict:
        import pickle as _pk_db
        pkl_p = db_path.with_suffix(".pkl")
        mtime = db_path.stat().st_mtime
        if pkl_p.exists():
            try:
                payload = _pk_db.loads(pkl_p.read_bytes())
                if abs(payload.get("mtime", 0) - mtime) < 0.01:
                    return payload["data"]
            except Exception:
                pass
        data = json.loads(db_path.read_text(encoding="utf-8"))
        try:
            pkl_p.write_bytes(_pk_db.dumps({"mtime": mtime, "data": data}, protocol=_pk_db.HIGHEST_PROTOCOL))
        except Exception:
            pass
        return data

    def _apply_loaded_db_payload(self, db_id: str, idx_data: dict, label_text: str):
        self.index_data = idx_data
        for k in ("fn_counts", "folder_counts", "meta_counts", "wdocs", "co_all", "seen_ids", "files", "bigrams", "vocab"):
            if hasattr(self, k):
                setattr(self, k, idx_data.get(k, {}))
        for ca in ("_cache__find_candidates", "_cache__get_cooccurrence_items", "_sorted_local_vocab", "_full_vocab_bigram_idx"):
            v = getattr(self, ca, None)
            if isinstance(v, dict):
                v.clear()
            else:
                setattr(self, ca, None)
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._flash_status(f"データベースを切り替えました: {label_text}")

    def _on_db_combo_changed(self, idx: int):
        if not hasattr(self, "db_combo") or idx < 0:
            return
        db_id = self.db_combo.itemData(idx)
        if not db_id:
            return
        cur_id = self.settings.value("active_db_id", "default", type=str)
        if db_id == cur_id:
            return
        self.settings.setValue("active_db_id", db_id)
        label_text = self.db_combo.currentText()
        mem_cache = self.__dict__.setdefault("_db_memory_cache", {})
        if cur_id and cur_id not in mem_cache and isinstance(getattr(self, "index_data", None), dict):
            mem_cache[cur_id] = self.index_data
        if db_id in mem_cache:
            self._apply_loaded_db_payload(db_id, mem_cache[db_id], label_text)
            return
        db_path = DB_DIR / f"{db_id}.json"
        if not db_path.exists():
            return
        self._flash_status(f"データベース読み込み中: {label_text}...")
        req_token = getattr(self, "_db_switch_seq", 0) + 1
        self._db_switch_seq = req_token

        def _deferred_load():
            if getattr(self, "_db_switch_seq", 0) != req_token:
                return
            try:
                data = self._load_db_fast(db_path)
                mem_cache[db_id] = data
            except Exception:
                data = {}
            self._apply_loaded_db_payload(db_id, data, label_text)

        QTimer.singleShot(20, _deferred_load)

    def _ensure_files(self):
        STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        if not BASE_DICT_FILE.exists():
            if _DEV_DICT_CANDIDATE.exists():
                shutil.copy2(_DEV_DICT_CANDIDATE, BASE_DICT_FILE)
            else:
                BASE_DICT_FILE.write_text(json.dumps(DEFAULT_BASE_DICT, ensure_ascii=False, indent=2), encoding="utf-8")
        if not SHARED_DICT_FILE.exists():
            SHARED_DICT_FILE.write_text(json.dumps({"ja_to_en": {}, "favorites": []}, ensure_ascii=False, indent=2), encoding="utf-8")
        if not USER_DICT_FILE.exists():
            USER_DICT_FILE.write_text(json.dumps({"ja_to_en": {}, "adopt_scores": {}, "favorites": [], "recent_history": []}, ensure_ascii=False, indent=2), encoding="utf-8")
        self._get_active_db_path()

    def _prewarm_search_cache(self):
        def _warm():
            try:
                to_katakana("あしおと")
                self._find_candidates("a", limit=5)
                self._find_candidates("あ", limit=5)
            except Exception:
                pass
        threading.Thread(target=_warm, daemon=True).start()

    def _run_bg_ssd_sync(self, notify_empty=False):
        if getattr(self, "_ssd_sync_running", False):
            return
        self._ssd_sync_running = True
        if notify_empty:
            self._flash_status("🔄 外付けドライブと同期中...", 15000)
        state = {"done": False, "logs": []}
        def _worker():
            try:
                import sync_manager as _sm
                state["logs"] = _sm.sync_all_connected_ssds(STORAGE_DIR) or []
            except Exception:
                pass
            finally:
                state["done"] = True
        def _poll_done():
            if not state["done"]:
                QTimer.singleShot(80, _poll_done)
                return
            self._ssd_sync_running = False
            logs = state["logs"]
            if logs:
                active_db = self._get_active_db_path()
                self.index_data = self._load_db_fast(active_db)
                self._refresh_db_combo()
                self._reload_dict(force=True)
                self.__dict__.setdefault("_cache__find_candidates", {}).clear()
                self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
                self._flash_status(f"✅ 同期完了: {logs[0]}", 5000)
            else:
                if notify_empty:
                    self._flash_status("✅ 同期完了（最新の状態です）", 3000)
                else:
                    self._flash_status("", 1)
            self._prewarm_search_cache()
        threading.Thread(target=_worker, daemon=True).start()
        QTimer.singleShot(80, _poll_done)

    def _load_all_data(self):
        """インデックス・マスター辞書・共有辞書・個人辞書をメモリに読み込む"""
        active_db = self._get_active_db_path()
        self.index_data = self._load_db_fast(active_db)
        self._refresh_db_combo()
        self._prewarm_search_cache()
        if not getattr(self, "_initial_bg_sync_scheduled", False):
            self._initial_bg_sync_scheduled = True
            QTimer.singleShot(300, lambda: self._run_bg_ssd_sync(notify_empty=False))
        self.base_dict = json.loads(BASE_DICT_FILE.read_text(encoding="utf-8"))
        self.shared_dict = json.loads(SHARED_DICT_FILE.read_text(encoding="utf-8"))
        self.user_dict = json.loads(USER_DICT_FILE.read_text(encoding="utf-8"))
        cleaned = False
        for d_obj in (self.user_dict, self.shared_dict):
            j2e = d_obj.get("ja_to_en", {})
            for bk in [k for k in j2e.keys() if len(k.strip()) <= 1 and k.isascii()]:
                del j2e[bk]
                cleaned = True
        if cleaned:
            USER_DICT_FILE.write_text(json.dumps(self.user_dict, ensure_ascii=False, indent=2), encoding="utf-8")
            SHARED_DICT_FILE.write_text(json.dumps(self.shared_dict, ensure_ascii=False, indent=2), encoding="utf-8")
        self._rebuild_lookup_tables()

    def _run_gossip_sync(self):
        """接続された外付けSSD間で共有辞書とお気に入りを自動マージする"""
        merged = sync_gossip_dictionaries(STORAGE_DIR)
        if merged > 0:
            self._load_all_data()
            self._refresh_drawer_lists()
            self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        if hasattr(self, "_rebuild_drawer_lists"):
            self._rebuild_drawer_lists()
            self._flash_status(f"外部SSDと辞書を自動同期 ({merged}件)")

    def _rebuild_lookup_tables(self):
        """日英・英日・英語同義語・ニュアンス解説の高速テーブルを再構築する"""
        self.ja_to_en = defaultdict(list)
        self.en_to_ja = defaultdict(list)
        self.en_synonyms = defaultdict(list)
        self.word_nuances = dict(self.base_dict.get("nuances", {}))

        for _ja_k, _en_list in self.ja_to_en.items():
            if isinstance(_en_list, list) and 2 <= len(_en_list) <= 6:
                _clean = [str(x).strip().lower() for x in _en_list if str(x).strip().isascii() and len(str(x).strip()) >= 3]
                for _a in _clean:
                    _cur = self.en_synonyms[_a]
                    for _b in _clean:
                        if _a != _b and _b not in _cur and len(_cur) < 12:
                            _cur.append(_b)
        for k, syns in self.base_dict.get("en_synonyms", {}).items():
            kl = k.lower().strip()
            for s in syns:
                sl = s.lower().strip()
                if sl and sl != kl and sl not in self.en_synonyms[kl]:
                    self.en_synonyms[kl].append(sl)
                if kl and kl != sl and kl not in self.en_synonyms[sl]:
                    self.en_synonyms[sl].append(kl)

        for src in (self.base_dict.get("ja_to_en", {}), self.shared_dict.get("ja_to_en", {}), self.user_dict.get("ja_to_en", {})):
            for ja, en_list in src.items():
                nk = to_katakana(ja).lower()
                if ja.isascii():
                    kl = ja.lower().strip()
                    for en in en_list:
                        el = en.lower().strip()
                        if el and el != kl and el not in self.en_synonyms[kl]:
                            self.en_synonyms[kl].append(el)
                        if kl and kl != el and kl not in self.en_synonyms[el]:
                            self.en_synonyms[el].append(kl)
                for en in en_list:
                    if en not in self.ja_to_en[nk]:
                        self.ja_to_en[nk].append(en)
                    el = en.lower()
                    if ja not in self.en_to_ja[el]:
                        is_kana = all(('\u30A0' <= ch <= '\u30FF' or ch == 'ー') for ch in ja)
                        if not is_kana and 1 <= len(ja) <= 5:
                            self.en_to_ja[el].insert(0, ja)
                        else:
                            self.en_to_ja[el].append(ja)
        self._cached_vocab = None
        self._pseudo_kana_cache = None
        self._fast_vocab_pmap = None
        self._cached_all_vocab_set = None
        self._vocab_precomp = None
        self._cache__get_cooccurrence_items = {}
        self._cache__find_candidates = {}
        self._precomputed_async = None
        self._ja_prefix_map = defaultdict(list)
        for nk in self.ja_to_en.keys():
            if nk:
                self._ja_prefix_map[nk[0]].append(nk)
                if len(nk) >= 2:
                    self._ja_prefix_map[nk[:2]].append(nk)

    def _init_ui(self):
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(370, 240)
        central = QWidget(objectName="CentralWidget")
        self.setCentralWidget(central)
        root_hbox = QHBoxLayout(central)
        root_hbox.setContentsMargins(4, 10, 12, 8)
        root_hbox.setSpacing(4)

        self._build_drawer_panel()
        self.main_hsplitter = QSplitter(Qt.Horizontal)
        self.main_hsplitter.setHandleWidth(8 if self.drawer_open else 0)
        self.main_hsplitter.setChildrenCollapsible(False)

        self.right_shell = QWidget()
        right_hbox = QHBoxLayout(self.right_shell)
        right_hbox.setContentsMargins(0, 0, 0, 0)
        right_hbox.setSpacing(5)

        self.drawer_tab_btn = QPushButton("▶" if self.drawer_open else "◀")
        self.drawer_tab_btn.setCursor(Qt.PointingHandCursor)
        self.drawer_tab_btn.setToolTip("クリック: 左引き出しパネルを開閉（開いた後は境界線を左右ドラッグで幅調整）")
        self.drawer_tab_btn.clicked.connect(self._toggle_drawer)
        right_hbox.addWidget(self.drawer_tab_btn)

        self.main_panel = QWidget()
        main_layout = QVBoxLayout(self.main_panel)
        main_layout.setContentsMargins(0, 0, 4, 0)
        main_layout.setSpacing(8)
        right_hbox.addWidget(self.main_panel, 1)

        self.main_hsplitter.addWidget(self.drawer_panel)
        self.main_hsplitter.addWidget(self.right_shell)
        self.main_hsplitter.setStretchFactor(0, 0)
        self.main_hsplitter.setStretchFactor(1, 1)
        self.main_hsplitter.splitterMoved.connect(self._on_hsplitter_moved)
        root_hbox.addWidget(self.main_hsplitter, 1)

        self._build_header_bar(main_layout)
        self._build_precision_card(main_layout)
        self._build_search_card(main_layout)
        self._build_suggest_card(main_layout)
        self._build_preview_and_action_card(main_layout)

        self.dnd_lbl = QLabel("Soundminer書き出しテキスト(.txt) や 効果音フォルダ を画面内のどこかにドラッグ＆ドロップで追加")
        self.dnd_lbl.setAlignment(Qt.AlignCenter)
        self.dnd_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.dnd_lbl.setStyleSheet("font-size: 10px; color: #7B8494;")
        main_layout.addWidget(self.dnd_lbl)

    def _build_drawer_panel(self):
        """左引き出しパネル（上段: お気に入り / 下段: 検索頻度・履歴TOP40）を構築する"""
        self.drawer_panel = QWidget()
        self.drawer_panel.setVisible(self.drawer_open)
        dl = QVBoxLayout(self.drawer_panel)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(0)

        self.drawer_splitter = QSplitter(Qt.Vertical)
        self.drawer_splitter.setHandleWidth(8)
        self.drawer_splitter.setChildrenCollapsible(False)

        top_pane = QWidget(objectName="SectionCard")
        top_v = QVBoxLayout(top_pane)
        top_v.setContentsMargins(9, 8, 9, 8)
        top_v.setSpacing(5)
        fav_hdr = QHBoxLayout()
        fav_hdr.setSpacing(4)
        self.fav_title_lbl = QLabel("★ お気に入り")
        self.fav_title_lbl.setObjectName("SectionTitle")
        fav_hdr.addWidget(self.fav_title_lbl)
        fav_hdr.addStretch()
        self.fav_add_btn = QPushButton("+ 追加")
        self.fav_add_btn.setObjectName("SubBtn")
        self.fav_add_btn.setCursor(Qt.PointingHandCursor)
        self.fav_add_btn.setToolTip("現在の入力ワード・選択ワード（または手入力）をお気に入りに追加")
        self.fav_add_btn.clicked.connect(self._add_favorite_prompt)
        fav_hdr.addWidget(self.fav_add_btn)
        top_v.addLayout(fav_hdr)

        self.fav_scroll = QScrollArea()
        self.fav_scroll.setWidgetResizable(True)
        self.fav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.fav_container = FavoriteListContainer()
        self.fav_container.reordered.connect(self._on_favorite_reordered)
        self.fav_flow = QVBoxLayout(self.fav_container)
        self.fav_flow.setContentsMargins(2, 2, 2, 2)
        self.fav_flow.setSpacing(4)
        self.fav_scroll.setWidget(self.fav_container)
        top_v.addWidget(self.fav_scroll, 1)

        bot_pane = QWidget(objectName="SectionCard")
        bot_v = QVBoxLayout(bot_pane)
        bot_v.setContentsMargins(9, 8, 9, 8)
        bot_v.setSpacing(5)
        rk_hdr = QHBoxLayout()
        rk_hdr.setSpacing(4)
        self.rank_title_lbl = QLabel("検索頻度 TOP40")
        self.rank_title_lbl.setObjectName("SectionTitle")
        rk_hdr.addWidget(self.rank_title_lbl)
        rk_hdr.addStretch()
        self.rank_toggle_btn = QPushButton("頻度 ⇄ 履歴")
        self.rank_toggle_btn.setObjectName("SubBtn")
        self.rank_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.rank_toggle_btn.setToolTip("クリックで「検索頻度順」と「検索履歴順」を切替")
        self.rank_toggle_btn.clicked.connect(self._toggle_rank_mode)
        rk_hdr.addWidget(self.rank_toggle_btn)
        bot_v.addLayout(rk_hdr)

        self.rank_scroll = QScrollArea()
        self.rank_scroll.setWidgetResizable(True)
        self.rank_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rank_container = QWidget()
        self.rank_flow = QVBoxLayout(self.rank_container)
        self.rank_flow.setContentsMargins(2, 2, 2, 2)
        self.rank_flow.setSpacing(4)
        self.rank_scroll.setWidget(self.rank_container)
        bot_v.addWidget(self.rank_scroll, 1)

        self.drawer_splitter.addWidget(top_pane)
        self.drawer_splitter.addWidget(bot_pane)
        saved_split = self.settings.value("drawer_split_state")
        if saved_split:
            self.drawer_splitter.restoreState(saved_split)
        self.drawer_splitter.splitterMoved.connect(lambda pos, idx: self.settings.setValue("drawer_split_state", self.drawer_splitter.saveState()))
        dl.addWidget(self.drawer_splitter, 1)

    def _build_header_bar(self, parent_layout: QVBoxLayout):
        """DAW切替・送信動作モード・右端5つのツールアイコンバーを構築する"""
        header = QHBoxLayout()
        header.setSpacing(3)
        self.daw_btns = {}
        for key, label in [("SM", "SM"), ("REAPER", "REAPER"), ("PT", "PT"), ("Soundly", "Soundly")]:
            b = QPushButton(label)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda checked=False, k=key: self._set_daw(k))
            self.daw_btns[key] = b
            header.addWidget(b)

        self.action_btn = QPushButton()
        self.action_btn.setCursor(Qt.PointingHandCursor)
        self.action_btn.setToolTip("送信時の動作モード切替（自動ペースト / コピーのみ）")
        self.action_btn.clicked.connect(self._toggle_action)
        header.addWidget(self.action_btn)
        header.addStretch()

        for attr, tip, slot in [
            ("db_toggle_btn", "データベース選択バーの表示／非表示を切り替え", self._toggle_db_bar),
            ("slider_toggle_btn", "検索精度・絞り込み幅の調整バーを開閉", self._toggle_precision_bar),
            ("theme_btn", "ライト / ダークモード切替", self._toggle_theme),
            ("menu_btn", "辞書構築・アップデートメニュー", self._show_settings_menu),
            ("zoom_btn", "表示倍率（ズーム: 75%〜200%）", self._show_zoom_menu),
            ("pin_btn", "常に手前に表示 ON/OFF（送信時は自動で一時解除）", self._toggle_pin),
        ]:
            btn = QPushButton()
            btn.setFixedSize(28, 28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            setattr(self, attr, btn)
            header.addWidget(btn)
        parent_layout.addLayout(header)
        self.db_bar_widget = QWidget()
        db_bar = QHBoxLayout(self.db_bar_widget)
        db_bar.setContentsMargins(0, 0, 0, 0)
        db_bar.setSpacing(6)
        self.db_lbl = QLabel("DB:")
        self.db_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #7B8494;")
        self.db_combo = QComboBox()
        self.db_combo.setObjectName("DbSelectorCombo")
        self.db_combo.setCursor(Qt.PointingHandCursor)
        self.db_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.db_combo.setToolTip("検索対象のローカル効果音データベースを切り替え")
        self.db_combo.currentIndexChanged.connect(self._on_db_combo_changed)
        db_bar.addWidget(self.db_lbl)
        db_bar.addWidget(self.db_combo, 1)
        parent_layout.addWidget(self.db_bar_widget)
        show_db = self.settings.value("show_db_bar", True, type=bool)
        self.db_bar_widget.setVisible(show_db)

    def _build_precision_card(self, parent_layout: QVBoxLayout):
        """検索精度と関連語表示数を調整する折りたたみスライダーカードを構築する"""
        self.prec_card = QWidget(objectName="SectionCard")
        self.prec_card.setVisible(False)
        pl = QVBoxLayout(self.prec_card)
        pl.setContentsMargins(12, 7, 12, 7)
        pl.setSpacing(5)

        ptop = QHBoxLayout()
        self.prec_lbl = QLabel(f"候補・紐付け単語の検索精度: {self.precision_pct}% {'（規定値）' if self.precision_pct == 50 else ''}")
        self.prec_lbl.setObjectName("SectionTitle")
        ptop.addWidget(self.prec_lbl)
        ptop.addStretch()
        self.rst_prec_btn = QPushButton("すべて規定値に戻す")
        self.rst_prec_btn.setObjectName("SubBtn")
        self.rst_prec_btn.setStyleSheet("padding: 2px 7px; font-size: 10px;")
        self.rst_prec_btn.clicked.connect(self._reset_sliders_default)
        ptop.addWidget(self.rst_prec_btn)
        pl.addLayout(ptop)

        srow = QHBoxLayout()
        srow.addWidget(QLabel("広く拾う(0%)"))
        self.prec_slider = QSlider(Qt.Horizontal)
        self.prec_slider.setRange(0, 50)
        self.prec_slider.setSingleStep(1)
        self.prec_slider.setPageStep(5)
        self.prec_slider.setTickPosition(QSlider.TicksBelow)
        self.prec_slider.setTickInterval(5)
        self.prec_slider.setValue(self.precision_pct // 2)
        self.prec_slider.valueChanged.connect(self._on_precision_changed)
        srow.addWidget(self.prec_slider, 1)
        srow.addWidget(QLabel("厳密(100%)"))
        pl.addLayout(srow)

        rtop = QHBoxLayout()
        self.rel_lbl = QLabel(f"一緒に使われやすい関連語の表示数: {self.rel_limit}件 {'（規定値）' if self.rel_limit == 25 else ''}")
        self.rel_lbl.setObjectName("SectionTitle")
        rtop.addWidget(self.rel_lbl)
        rtop.addStretch()
        pl.addLayout(rtop)

        rrow = QHBoxLayout()
        rrow.addWidget(QLabel("最大(50件)"))
        self.rel_slider = QSlider(Qt.Horizontal)
        self.rel_slider.setRange(0, 45)
        self.rel_slider.setSingleStep(1)
        self.rel_slider.setPageStep(5)
        self.rel_slider.setTickPosition(QSlider.TicksBelow)
        self.rel_slider.setTickInterval(5)
        self.rel_slider.setValue(50 - self.rel_limit)
        self.rel_slider.valueChanged.connect(self._on_rel_slider_changed)
        rrow.addWidget(self.rel_slider, 1)
        rrow.addWidget(QLabel("最小(5件)"))
        pl.addLayout(rrow)
        parent_layout.addWidget(self.prec_card)

    def _build_search_card(self, parent_layout: QVBoxLayout):
        """検索入力欄・マイクボタン・4つの検索オプション・確定済みチップ領域を構築する"""
        c1 = QWidget(objectName="SectionCard")
        c1.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(10, 9, 10, 9)
        l1.setSpacing(6)

        sbox_row = QHBoxLayout()
        sbox_row.setSpacing(6)
        self.search_input = PredictiveLineEdit()
        self.search_input.setMinimumHeight(34)
        self.search_input.setPlaceholderText("日本語 / 英語 / ローマ字で入力（Returnで確定・↓で候補）…")
        # macOS 15 IME安定化のため ImhNoPredictiveText は設定しない
        self.search_input.textChanged.connect(self._on_text_changed)
        self.search_input.tabPressed.connect(self._accept_prediction_or_spell)
        self.search_input.returnPressed.connect(self._on_input_return)
        sbox_row.addWidget(self.search_input, 1)

        self.mic_btn = QPushButton()
        self.mic_btn.setFixedSize(34, 34)
        self.mic_btn.setIconSize(QSize(17, 17))
        self.mic_btn.setCursor(Qt.PointingHandCursor)
        self.mic_btn.setToolTip(f"左クリック: 音声入力 ON/OFF（{self.voice_shortcut}）\n右クリック: タイムアウト秒数（縦スライダー）")
        self.mic_btn.setContextMenuPolicy(Qt.CustomContextMenu)
        self.mic_btn.customContextMenuRequested.connect(self._show_mic_timeout_menu)
        self.mic_btn.clicked.connect(self._toggle_voice_input)
        sbox_row.addWidget(self.mic_btn)
        if not is_voice_available():
            _, _v_reason = detect_voice_backend()
            self.mic_btn.setEnabled(False)
            self.mic_btn.setToolTip(f"音声入力非対応環境: {_v_reason}")
        l1.addLayout(sbox_row)

        self.opt_layout = QHBoxLayout()
        self.opt_layout.setSpacing(12)
        opt = self.opt_layout
        self.folder_chk = QCheckBox("フォルダ名も含める")
        self.folder_chk.setChecked(self.include_folder)
        self.folder_chk.stateChanged.connect(self._on_folder_chk)
        opt.addWidget(self.folder_chk)

        self.meta_chk = QCheckBox("メタデータを含める")
        self.meta_chk.setChecked(self.include_meta)
        self.meta_chk.stateChanged.connect(self._on_meta_chk)
        opt.addWidget(self.meta_chk)
        self._update_meta_tooltip()

        self.pred_chk = QCheckBox("予測変換")
        self.pred_chk.setChecked(self.enable_predict)
        self.pred_chk.stateChanged.connect(self._on_pred_chk)
        opt.addWidget(self.pred_chk)

        self.spell_chk = QCheckBox("スペル補正")
        self.spell_chk.setChecked(self.enable_spellcheck)
        self.spell_chk.stateChanged.connect(self._on_spell_chk)
        opt.addWidget(self.spell_chk)
        opt.addStretch()

        self.status_lbl = QLabel("Ready")
        self.status_lbl.setStyleSheet(f"font-size: {self._status_font_px()}px; color: {ACCENT_BLUE}; font-weight: bold;")
        opt.addWidget(self.status_lbl)
        l1.addLayout(opt)

        self.active_chips_container = QWidget()
        self.active_chips_layout = FlowLayout(self.active_chips_container, margin=0, spacing=5)
        l1.addWidget(self.active_chips_container)
        parent_layout.addWidget(c1)

    def _build_suggest_card(self, parent_layout: QVBoxLayout):
        """変換候補・紐付け単語・共起関連語のスクロールカードを構築する"""
        c2 = QWidget(objectName="SectionCard")
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(10, 7, 10, 7)
        l2.setSpacing(4)
        self.suggest_scroll = QScrollArea()
        self.suggest_scroll.setWidgetResizable(True)
        self.suggest_scroll.setMinimumHeight(16)
        self.suggest_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.suggest_container = QWidget()
        self.suggest_vbox = QVBoxLayout(self.suggest_container)
        self.suggest_vbox.setContentsMargins(0, 0, 0, 0)
        self.suggest_vbox.setSpacing(6)
        self.suggest_scroll.setWidget(self.suggest_container)
        l2.addWidget(self.suggest_scroll, 1)
        parent_layout.addWidget(c2, 1)

    def _build_preview_and_action_card(self, parent_layout: QVBoxLayout):
        """クエリプレビュー・合計ヒット数・OR/AND切替・送信ボタンを構築する"""
        c3 = QWidget(objectName="SectionCard")
        c3.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(10, 8, 10, 8)
        l3.setSpacing(6)

        prow = QHBoxLayout()
        prow.setSpacing(6)
        pbox = QWidget(objectName="PreviewBox")
        pbin = QHBoxLayout(pbox)
        pbin.setContentsMargins(10, 7, 10, 7)
        self.query_preview_lbl = QLabel("(確定ワードがここに表示されます)")
        self.query_preview_lbl.setObjectName("QueryText")
        self.query_preview_lbl.setWordWrap(True)
        pbin.addWidget(self.query_preview_lbl, 1)
        self.total_hit_lbl = QLabel("")
        self.total_hit_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pbin.addWidget(self.total_hit_lbl)
        prow.addWidget(pbox, 1)

        seg_box = QHBoxLayout()
        seg_box.setSpacing(2)
        self.or_btn = QPushButton("OR (広げる)")
        self.or_btn.setCursor(Qt.PointingHandCursor)
        self.or_btn.clicked.connect(lambda: self._set_logic_mode("OR"))
        self.and_btn = QPushButton("AND (絞る)")
        self.and_btn.setCursor(Qt.PointingHandCursor)
        self.and_btn.clicked.connect(lambda: self._set_logic_mode("AND"))
        seg_box.addWidget(self.or_btn)
        seg_box.addWidget(self.and_btn)
        prow.addLayout(seg_box)
        l3.addLayout(prow)

        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.exec_btn = QPushButton("Soundminerへ自動送信 (⌘+S)")
        self.exec_btn.setObjectName("ActionBtn")
        self.exec_btn.setIconSize(QSize(14, 14))
        self.exec_btn.setCursor(Qt.PointingHandCursor)
        self.exec_btn.clicked.connect(self._execute_primary_action)
        self.learn_btn = QPushButton("+ Link Word")
        self.learn_btn.setObjectName("SubBtn")
        self.learn_btn.setCursor(Qt.PointingHandCursor)
        self.learn_btn.clicked.connect(self._manual_learn_dialog)
        self.clear_btn = QPushButton("クリア")
        self.clear_btn.setObjectName("SubBtn")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear_all)
        brow.addWidget(self.exec_btn, 1)
        brow.addWidget(self.learn_btn)
        brow.addWidget(self.clear_btn)
        l3.addLayout(brow)
        parent_layout.addWidget(c3)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.ApplicationActivate:
            if self.temp_unpinned and self.is_pinned:
                self.temp_unpinned = False
                self._apply_pin_state()
        elif event.type() == QEvent.KeyPress:
            key, mods = event.key(), event.modifiers()
            if key in (Qt.Key_Meta, Qt.Key_Control, Qt.Key_Alt):
                if sys.platform == "darwin":
                    mod_name = "Ctrl" if key == Qt.Key_Meta else ("Cmd" if key == Qt.Key_Control else "Option")
                else:
                    mod_name = "Ctrl" if key == Qt.Key_Control else ("Win" if key == Qt.Key_Meta else "Alt")
                now = time.time()
                prev_m, prev_t = self._last_mod_tap
                if prev_m == mod_name and 0.05 < (now - prev_t) < 0.42:
                    self._last_mod_tap = ("", 0.0)
                    if self.voice_shortcut == f"{mod_name} ×2":
                        self._toggle_voice_input()
                        return True
                else:
                    self._last_mod_tap = (mod_name, now)
            pressed_sc = format_key_event(key, mods)
            if pressed_sc:
                if pressed_sc == self.send_shortcut:
                    if pressed_sc == "Return":
                        if self.search_input.hasFocus():
                            if not self.search_input.text().strip() and not getattr(self.search_input, "preedit_str", ""):
                                self.search_input.clearFocus()
                                self.setFocus()
                                return True
                            return False
                        if time.time() - getattr(self, "_last_commit_time", 0.0) < 0.35:
                            return True
                    self._execute_primary_action()
                    return True
                if pressed_sc == self.voice_shortcut:
                    self._toggle_voice_input()
                    return True
            if mods & (Qt.ControlModifier | Qt.MetaModifier):
                if key == Qt.Key_Z:
                    if not (obj == self.search_input and self.search_input.text()):
                        if mods & Qt.ShiftModifier:
                            if self._redo_favorite_reorder():
                                return True
                        else:
                            if self._undo_favorite_reorder():
                                return True
                if key in (Qt.Key_Plus, Qt.Key_Equal):
                    self._change_zoom(5)
                    return True
                elif key == Qt.Key_Minus:
                    self._change_zoom(-5)
                    return True
                elif key == Qt.Key_0:
                    self._set_zoom(100)
                    return True
            if obj == self.search_input and key in (Qt.Key_Tab, Qt.Key_Right):
                has_hint = bool(getattr(self.search_input, "ghost_suffix", "") or getattr(self.search_input, "correction_hint", ""))
                if has_hint and (key == Qt.Key_Tab or self.search_input.cursorPosition() >= len(self.search_input.text())):
                    if self._accept_prediction_or_spell():
                        return True
            if self.focused_chip_idx != -1 and len(self.chip_buttons) > 0 and obj is not self:
                if key in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Right, Qt.Key_Left, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                    self.keyPressEvent(event)
                    return True
            if obj == self.search_input and key == Qt.Key_Down and len(self.chip_buttons) > 0:
                pos, length = self.search_input.cursorPosition(), len(self.search_input.text())
                if pos < length:
                    self.search_input.setCursorPosition(length)
                else:
                    self.focused_chip_idx = 0
                    self.search_input.clearFocus()
                    self.setFocus()
                    self._highlight_chips()
                return True
        return super().eventFilter(obj, event)

    def _focus_search_box(self):
        if not self.search_input.hasFocus():
            self.search_input.setFocus()
            _start_freeze_watchdog(self)
            self.search_input.selectAll()
            self.focused_chip_idx = -1
            self._highlight_chips()

    def _chip_global_center(self, btn):
        container = self.suggest_scroll.widget() if hasattr(self, "suggest_scroll") else None
        if container is not None and btn.parentWidget() is not None:
            pt = btn.mapTo(container, btn.rect().center())
            return pt.x(), pt.y()
        r = btn.geometry()
        return r.center().x(), r.center().y()

    def _move_chip_focus_vertical(self, direction: int):
        n = len(self.chip_buttons)
        if n == 0:
            return
        if self.focused_chip_idx < 0 or self.focused_chip_idx >= n:
            self.focused_chip_idx = 0
            return
        cur_cx, cur_cy = self._chip_global_center(self.chip_buttons[self.focused_chip_idx])
        candidates = []
        for i, b in enumerate(self.chip_buttons):
            if i == self.focused_chip_idx:
                continue
            bx, by = self._chip_global_center(b)
            dy = by - cur_cy
            if (direction > 0 and dy > 10) or (direction < 0 and dy < -10):
                candidates.append((abs(dy), abs(bx - cur_cx), i))
        if not candidates:
            if direction < 0:
                self.focused_chip_idx = -1
                self.search_input.setFocus()
                self.search_input.setCursorPosition(len(self.search_input.text()))
            return
        min_dy = min(c[0] for c in candidates)
        same_row = sorted([c for c in candidates if abs(c[0] - min_dy) <= 12], key=lambda x: x[1])
        self.focused_chip_idx = same_row[0][2]

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key_S and (mods & (Qt.ControlModifier | Qt.MetaModifier)):
            self._execute_primary_action()
            return
        n = len(self.chip_buttons)
        if n > 0 and key in (Qt.Key_Down, Qt.Key_Up, Qt.Key_Right, Qt.Key_Left):
            if self.focused_chip_idx == -1:
                self.focused_chip_idx = 0 if key in (Qt.Key_Down, Qt.Key_Right) else n - 1
            elif key == Qt.Key_Right:
                self.focused_chip_idx = (self.focused_chip_idx + 1) % n
            elif key == Qt.Key_Left:
                self.focused_chip_idx = (self.focused_chip_idx - 1) % n
            elif key == Qt.Key_Down:
                self._move_chip_focus_vertical(1)
            elif key == Qt.Key_Up:
                self._move_chip_focus_vertical(-1)
            self._highlight_chips()
            return
        if self.focused_chip_idx != -1:
            if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                tok = self.chip_tokens[self.focused_chip_idx]
                self.focused_chip_idx = -1
                self._on_chip_clicked(tok)
                return
            elif key in (Qt.Key_Tab, Qt.Key_Escape):
                self.focused_chip_idx = -1
                self._highlight_chips()
                self.search_input.setFocus()
                return
            elif event.text() and event.text().isprintable():
                self.focused_chip_idx = -1
                self._highlight_chips()
                self.search_input.setFocus()
                self.search_input.insert(event.text())
                return
        if key == Qt.Key_Escape:
            self._clear_all()
            return
        super().keyPressEvent(event)

    def focusNextPrevChild(self, next_child: bool) -> bool:
        return False

    def _highlight_chips(self):
        for i, btn in enumerate(self.chip_buttons):
            base_name = btn.property("_base_obj_name")
            if not base_name:
                cur_name = btn.objectName()
                base_name = cur_name if cur_name and cur_name != "TagChipSelected" else "TagChip"
                btn.setProperty("_base_obj_name", base_name)
            is_sel = (i == self.focused_chip_idx)
            btn.setObjectName("TagChipSelected" if is_sel else base_name)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            if is_sel:
                self.suggest_scroll.ensureWidgetVisible(btn, 0, 12)

    # ------------------------------------------
    # 左引き出しパネル（お気に入り・検索頻度・履歴TOP40）
    # ------------------------------------------
    def _update_drawer_header_labels(self):
        if not hasattr(self, "fav_title_lbl"):
            return
        compact = (self.drawer_base_w < 145)
        self.fav_title_lbl.setText("★" if compact else "★ お気に入り")
        if hasattr(self, "fav_add_btn"):
            self.fav_add_btn.setText("+" if compact else "+ 追加")
        if self.rank_mode == "FREQ":
            self.rank_title_lbl.setText("頻度40" if compact else "検索頻度 TOP40")
            if hasattr(self, "rank_toggle_btn"):
                self.rank_toggle_btn.setText("頻度⇄" if compact else "[頻度] ⇄ 履歴")
        else:
            self.rank_title_lbl.setText("履歴40" if compact else "検索履歴 TOP40")
            if hasattr(self, "rank_toggle_btn"):
                self.rank_toggle_btn.setText("履歴⇄" if compact else "頻度 ⇄ [履歴]")

    def _on_hsplitter_moved(self, pos: int, index: int):
        if not self.drawer_open:
            return
        z_scale = max(0.75, min(2.00, self.zoom_pct / 100.0))
        sizes = self.main_hsplitter.sizes()
        if sizes and sizes[0] > 0:
            self.drawer_base_w = max(126, int(round(sizes[0] / z_scale)))
            self.settings.setValue("drawer_base_w", self.drawer_base_w)
            self._update_drawer_header_labels()

    def _toggle_drawer(self):
        z_scale = max(0.75, min(2.00, self.zoom_pct / 100.0))
        delta_w = int(round((self.drawer_base_w + 8) * z_scale))
        g = self.geometry()
        right_edge = g.x() + g.width()
        self.drawer_open = not self.drawer_open
        self.settings.setValue("drawer_open", self.drawer_open)
        self.drawer_panel.setVisible(self.drawer_open)
        self.main_hsplitter.setHandleWidth(8 if self.drawer_open else 0)
        self._apply_theme_and_styles()
        if self.drawer_open:
            new_w = g.width() + delta_w
            new_x = max(0, right_edge - new_w)
            self.setGeometry(new_x, g.y(), new_w, g.height())
            dw = int(round(self.drawer_base_w * z_scale))
            self.main_hsplitter.setSizes([dw, max(self._safe_main_min_w(z_scale), new_w - dw - 24)])
            self._refresh_drawer_lists()
        else:
            new_w = max(self.minimumWidth(), g.width() - delta_w)
            new_x = right_edge - new_w
            self.setGeometry(new_x, g.y(), new_w, g.height())

    def _get_favorites(self) -> list:
        favs = []
        for src in (self.shared_dict.get("favorites", []), self.user_dict.get("favorites", [])):
            for w in src:
                if w and w not in favs:
                    favs.append(w)
        return favs

    def _add_favorite(self, word: str):
        w = word.strip()
        if not w:
            return
        for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
            lst = d_obj.setdefault("favorites", [])
            if w not in lst:
                lst.insert(0, w)
            f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        self._refresh_drawer_lists()
        self._flash_status(f"★ お気に入り登録: {w}")

    def _save_favorites_order(self, favs: list):
        for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
            d_obj["favorites"] = list(favs)
            f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        self._refresh_drawer_lists()

    def _on_favorite_reordered(self, word: str, target_idx: int):
        favs = self._get_favorites()
        if word not in favs:
            return
        before = list(favs)
        old_idx = favs.index(word)
        favs.pop(old_idx)
        if target_idx > old_idx:
            target_idx -= 1
        target_idx = max(0, min(len(favs), target_idx))
        favs.insert(target_idx, word)
        if favs == before:
            return
        self._fav_undo_list = before
        self._fav_redo_list = None
        self._save_favorites_order(favs)
        self._flash_status(f"並び替え完了: {word}（⌘+Zで元に戻す）")

    def _undo_favorite_reorder(self) -> bool:
        if not self._fav_undo_list:
            return False
        self._fav_redo_list = self._get_favorites()
        self._save_favorites_order(self._fav_undo_list)
        self._fav_undo_list = None
        self._flash_status("↩ お気に入りの並び替えを元に戻しました")
        return True

    def _redo_favorite_reorder(self) -> bool:
        if not self._fav_redo_list:
            return False
        self._fav_undo_list = self._get_favorites()
        self._save_favorites_order(self._fav_redo_list)
        self._fav_redo_list = None
        self._flash_status("↪ お気に入りの並び替えをやり直しました")
        return True

    def _remove_favorite(self, word: str):
        for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
            lst = d_obj.get("favorites", [])
            if word in lst:
                lst.remove(word)
                f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        self._refresh_drawer_lists()
        self._flash_status(f"お気に入り解除: {word}")

    def _add_favorite_prompt(self):
        seed = self.search_input.text().strip() or (self.selected_tokens[-1] if self.selected_tokens else "")
        txt, ok = QInputDialog.getText(self, "お気に入り登録", "登録したい単語を入力してください:", text=seed)
        if ok and txt.strip():
            self._add_favorite(txt.strip())

    def _toggle_rank_mode(self):
        self.rank_mode = "HIST" if self.rank_mode == "FREQ" else "FREQ"
        self.settings.setValue("rank_mode", self.rank_mode)
        self._refresh_drawer_lists()

    def _format_drawer_label(self, word: str) -> str:
        if word.isascii():
            hints = self.en_to_ja.get(word.lower(), [])
            if hints:
                return f"{word} [{hints[0]}]"
        return word

    def _refresh_drawer_lists(self):
        if not hasattr(self, "fav_flow") or not hasattr(self, "rank_flow"):
            return
        for fl in (self.fav_flow, self.rank_flow):
            while fl.count():
                it = fl.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()

        for fav in self._get_favorites():
            w_part, h_part = self._format_chip_parts(fav, setting_key="show_fav_hint")
            btn = FavoriteChip(fav, display_text=w_part, dark=self.dark_mode, hint_str=h_part, count_str="")
            btn.clicked.connect(lambda checked=False, t=fav: self._on_chip_clicked(t))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, t=fav, b=btn: self._show_fav_chip_menu(b, pos, t))
            self.fav_flow.addWidget(btn, 0, Qt.AlignLeft)

        self._update_drawer_header_labels()
        if self.rank_mode == "FREQ":
            scores = self.user_dict.get("adopt_scores", {})
            ranked = [t for t, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)][:MAX_HISTORY_ITEMS]
        else:
            ranked = self.user_dict.get("recent_history", [])[:MAX_HISTORY_ITEMS]

        for tok in ranked:
            w_part, h_part = self._format_chip_parts(tok, setting_key="show_rank_hint")
            hint_col = "#CBD5E1" if bool(getattr(self, "dark_mode", False) or getattr(self, "is_dark", False)) else "#5A6577"
            btn = RichTagChip(w_part, "", "", hint_str=h_part, hint_color=hint_col)
            btn.setObjectName("TagChip")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip("左クリック: 検索ワードに追加 / 右クリック: ★お気に入りに登録")
            apply_soft_shadow(btn, self.dark_mode)
            btn.clicked.connect(lambda checked=False, t=tok: self._on_chip_clicked(t))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, t=tok, b=btn: self._show_cand_chip_menu(b, pos, t))
            self.rank_flow.addWidget(btn, 0, Qt.AlignLeft)
        self.fav_flow.addStretch()
        self.rank_flow.addStretch()

    def _show_fav_chip_menu(self, btn, pos, token: str):
        menu = QMenu(self)
        act_del = menu.addAction(f"「{token}」をお気に入りから削除")
        act_undo = None
        act_redo = None
        if self._fav_undo_list or self._fav_redo_list:
            menu.addSeparator()
            if self._fav_undo_list:
                act_undo = menu.addAction("↩ 直前の並び替えを元に戻す (⌘+Z)")
            if self._fav_redo_list:
                act_redo = menu.addAction("↪ 並び替えをやり直す (⌘+⇧+Z)")
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen == act_del:
            self._remove_favorite(token)
        elif act_undo and chosen == act_undo:
            self._undo_favorite_reorder()
        elif act_redo and chosen == act_redo:
            self._redo_favorite_reorder()

    def _show_cand_chip_menu(self, btn, pos, token: str):
        menu = QMenu(self)
        act_fav = menu.addAction(f"★ 「{token}」をお気に入りに登録")
        if menu.exec(btn.mapToGlobal(pos)) == act_fav:
            self._add_favorite(token)

    # ------------------------------------------
    # DAW選択・検索スコープ・テーマ＆ズーム適用
    # ------------------------------------------
    def _toggle_db_bar(self):
        if not hasattr(self, "db_bar_widget"):
            return
        vis = not self.db_bar_widget.isVisible()
        self.db_bar_widget.setVisible(vis)
        self.settings.setValue("show_db_bar", vis)
        self._apply_theme_and_styles()

    def _toggle_precision_bar(self):
        self.prec_card.setVisible(not self.prec_card.isVisible())
        self._apply_theme_and_styles()

    def _on_precision_changed(self, val: int):
        self.precision_pct = val * 2
        self._precomputed_async = None
        self.settings.setValue("precision_pct", self.precision_pct)
        self.prec_lbl.setText(f"候補・紐付け単語の検索精度: {self.precision_pct}% {'（規定値）' if self.precision_pct == 50 else ''}")
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _on_rel_slider_changed(self, val: int):
        self.rel_limit = 50 - val
        self.settings.setValue("rel_limit", self.rel_limit)
        self.rel_lbl.setText(f"一緒に使われやすい関連語の表示数: {self.rel_limit}件 {'（規定値）' if self.rel_limit == 25 else ''}")
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _reset_sliders_default(self):
        self.prec_slider.setValue(25)
        self.rel_slider.setValue(25)

    def _set_logic_mode(self, mode: str):
        if self.target_daw == "PT":
            return
        self.daw_logic[self.target_daw] = mode
        self.settings.setValue(f"logic_{self.target_daw}", mode)
        self._apply_search_scope(self.include_meta, self.include_folder)
        self._apply_theme_and_styles()
        self._refresh_preview()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _current_scope_key(self) -> str:
        return f"PT_{self.pt_mode}" if self.target_daw == "PT" else self.target_daw

    def _get_saved_scope(self, scope_key: str) -> tuple:
        if scope_key == "PT_Import":
            return False, True
        def_m, def_f = DEFAULT_SCOPE_MAP.get(scope_key, (True, False))
        return (
            self.settings.value(f"scope_meta_{scope_key}", def_m, type=bool),
            self.settings.value(f"scope_folder_{scope_key}", def_f, type=bool),
        )

    def _save_current_scope(self):
        sk = self._current_scope_key()
        self.settings.setValue(f"scope_meta_{sk}", self.include_meta)
        self.settings.setValue(f"scope_folder_{sk}", self.include_folder)

    def _get_scope_warning(self, sk: str, has_meta: bool, has_folder: bool) -> str:
        if sk == "PT_WS" and has_folder:
            return "Workspace簡易検索ではフォルダ名は対象外です"
        if sk == "PT_Import" and has_meta:
            return "AudioImportではメタデータは検索されません"
        return ""

    def _update_meta_tooltip(self):
        if not hasattr(self, "meta_chk"):
            return
        if self.include_meta:
            self.meta_chk.setToolTip("ON メタデータを含む（ファイル名 ＋ メタ情報から検索）")
        else:
            self.meta_chk.setToolTip("OFF ファイル名のみ（メタ情報を除外しファイル名から検索／Pro Tools Audio Import向け）")

    def _apply_search_scope(self, want_meta: bool, want_folder: bool):
        is_pt_import = (self._current_scope_key() == "PT_Import")
        if is_pt_import:
            want_meta = False
            want_folder = True
        changed = False
        if getattr(self, "include_meta", True) != want_meta:
            self.include_meta = want_meta
            self.settings.setValue("include_meta", want_meta)
            if hasattr(self, "meta_chk"):
                self.meta_chk.blockSignals(True)
                self.meta_chk.setChecked(want_meta)
                self.meta_chk.blockSignals(False)
            changed = True
        if getattr(self, "include_folder", False) != want_folder:
            self.include_folder = want_folder
            self.settings.setValue("include_folder", want_folder)
            if hasattr(self, "folder_chk"):
                self.folder_chk.blockSignals(True)
                self.folder_chk.setChecked(want_folder)
                self.folder_chk.blockSignals(False)
            changed = True
        if hasattr(self, "meta_chk"):
            self.meta_chk.setEnabled(not is_pt_import)
            if is_pt_import:
                self.meta_chk.setToolTip("PT Audio Importではメタデータは検索されません")
            else:
                self._update_meta_tooltip()
        if hasattr(self, "folder_chk"):
            is_sm_mode = (getattr(self, "target_daw", "") == "SM")
            if is_sm_mode:
                self.include_folder = False
                self.folder_chk.blockSignals(True)
                self.folder_chk.setChecked(False)
                self.folder_chk.blockSignals(False)
                self.folder_chk.setEnabled(False)
                self.folder_chk.setToolTip("Soundminer では通常検索にフォルダ名も含まれるため無効化されています")
            else:
                self.folder_chk.setEnabled(not is_pt_import)
                if is_pt_import:
                    self.folder_chk.setToolTip("PT Audio Importでは常にフォルダ名も検索されます")
                else:
                    self.folder_chk.setToolTip("フォルダパス内の単語も検索対象に含める")
        if changed:
            self._cached_vocab = None

    def _announce_search_scope(self):
        sk = self._current_scope_key()
        warn = self._get_scope_warning(sk, self.include_meta, self.include_folder)
        if warn:
            self._flash_status(warn, timeout_ms=20000)
            return
        parts = ["ファイル名"]
        if self.include_meta:
            parts.append("メタデータ")
        if self.include_folder:
            parts.append("フォルダ名")
        self._flash_status("検索対象: ファイル名のみ" if len(parts) == 1 else "検索対象: " + "＋".join(parts))

    def _set_daw(self, daw: str):
        if daw == "PT" and self.target_daw == "PT":
            self.pt_mode = "WS" if self.pt_mode == "Import" else "Import"
            self.settings.setValue("pt_mode", self.pt_mode)
        self.target_daw = daw
        self.settings.setValue("target_daw", daw)
        sk = self._current_scope_key()
        want_m, want_f = self._get_saved_scope(sk)
        self._apply_search_scope(want_meta=want_m, want_folder=want_f)
        warn = self._get_scope_warning(sk, want_m, want_f)
        if warn:
            self._flash_status(warn, timeout_ms=20000)
        else:
            mode_names = {
                "SM": "Soundminer モード",
                "REAPER": "REAPER モード",
                "PT_Import": "Pro Tools: Audio Importモード",
                "PT_WS": "Pro Tools: Workspaceモード",
                "Soundly": "Soundly モード",
            }
            parts = ["ファイル名"]
            if want_m:
                parts.append("メタデータ")
            if want_f:
                parts.append("フォルダ名")
            scope_str = "ファイル名のみ" if len(parts) == 1 else "＋".join(parts)
            self._flash_status(f"{mode_names.get(sk, daw)}（{scope_str}）")
        self._apply_theme_and_styles()
        self._refresh_preview()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _toggle_action(self):
        self.action_mode = "COPY" if self.action_mode == "PASTE" else "PASTE"
        self.settings.setValue("action_mode", self.action_mode)
        self._apply_theme_and_styles()

    def _toggle_theme(self):
        self.dark_mode = not self.dark_mode
        self.settings.setValue("dark_mode", self.dark_mode)
        if hasattr(self, "status_lbl") and any(k in self.status_lbl.text() for k in ("ヒットしません", "対象外です", "検索されません")):
            col = "#FDA4AF" if self.dark_mode else "#BE123C"
            self.status_lbl.setStyleSheet(f"font-size: {self._status_font_px()}px; color: {col}; font-weight: bold;")
        self._apply_theme_and_styles()
        self._refresh_preview()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _on_meta_chk(self, state):
        self.include_meta = bool(state)
        self.settings.setValue("include_meta", self.include_meta)
        self._save_current_scope()
        self._cached_vocab = None
        self._update_meta_tooltip()
        self._announce_search_scope()
        self._refresh_preview()
        # removed dead hook: self._refresh_inline_hints(self.search_input.text())
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _on_folder_chk(self, state):
        self.include_folder = bool(state)
        self.settings.setValue("include_folder", self.include_folder)
        self._save_current_scope()
        self._announce_search_scope()
        self._refresh_preview()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))

    def _safe_main_min_w(self, z_scale: float) -> int:
        if z_scale <= 0.80:
            return 496
        elif z_scale < 1.0:
            return 500
        return int(round(505 * z_scale))

    def _safe_drawer_min_w(self, z_scale: float) -> int:
        return int(round(126 * z_scale))

    def _update_minimum_window_size(self):
        z_scale = max(0.75, min(2.00, getattr(self, "zoom_pct", 100) / 100.0))
        main_min = self._safe_main_min_w(z_scale)
        tab_and_margin = int(round(36 * z_scale))
        if getattr(self, "drawer_open", False):
            min_w = main_min + self._safe_drawer_min_w(z_scale) + tab_and_margin + 8
        else:
            min_w = main_min + tab_and_margin
        hint_h = self.centralWidget().minimumSizeHint().height() if self.centralWidget() else 0
        min_h = max(int(round(285 * z_scale)), hint_h)
        self.setMinimumSize(min_w, min_h)
        if self.width() < min_w or self.height() < min_h:
            self.resize(max(self.width(), min_w), max(self.height(), min_h))

    def _apply_theme_and_styles(self, drag_hover: bool = False):
        self.setStyleSheet(get_stylesheet(self.dark_mode, drag_hover=drag_hover, zoom_pct=self.zoom_pct))
        ic_color = "#F8FAFC" if self.dark_mode else "#334155"
        btn_bg = "#444A57" if self.dark_mode else "#E2E5EB"
        for btn in (self.theme_btn, self.menu_btn, self.zoom_btn):
            btn.setStyleSheet(f"background-color: {btn_bg}; border: none; border-radius: 7px;")
        self.zoom_btn.setIcon(make_vector_icon("zoom", ic_color))
        if self.prec_card.isVisible():
            self.slider_toggle_btn.setStyleSheet(f"background-color: {ACCENT_BLUE}; border: none; border-radius: 7px;")
            self.slider_toggle_btn.setIcon(make_vector_icon("slider", "#FFFFFF"))
        else:
            self.slider_toggle_btn.setStyleSheet(f"background-color: {btn_bg}; border: none; border-radius: 7px;")
            self.slider_toggle_btn.setIcon(make_vector_icon("slider", ic_color))
        self.theme_btn.setIcon(make_vector_icon("theme", ic_color))
        self.menu_btn.setIcon(make_vector_icon("gear", ic_color))
        self._apply_pin_state()

        z_scale = max(0.75, min(2.00, self.zoom_pct / 100.0))
        if hasattr(self, "rst_prec_btn"):
            self.rst_prec_btn.setStyleSheet(f"padding: {int(round(2 * z_scale))}px {int(round(7 * z_scale))}px; font-size: {int(round(10 * z_scale))}px;")
        if hasattr(self, "dnd_lbl"):
            self.dnd_lbl.setStyleSheet(f"font-size: {int(round(10 * z_scale))}px; color: #7B8494;")
        hdr_sz = int(round(28 * z_scale))
        lbl_fg = "#94A3B8" if self.dark_mode else "#64748B"
        if hasattr(self, "db_combo"):
            self.db_combo.setFixedHeight(hdr_sz)
            self.db_combo.setMinimumWidth(int(round(140 * z_scale)))
            self.db_combo.setMaximumWidth(16777215)
            if hasattr(self, "db_lbl"):
                self.db_lbl.setStyleSheet(f"font-size: {int(round(11 * z_scale))}px; font-weight: 600; color: {lbl_fg};")
            if self.dark_mode:
                c_bg, c_fg, c_bd, c_pop, c_sel = "#262B36", "#E2E8F0", "#384152", "#1E232D", ACCENT_BLUE
                lbl_fg = "#94A3B8"
            else:
                c_bg, c_fg, c_bd, c_pop, c_sel = "#E8ECF2", "#1E293B", "#CBD5E1", "#FFFFFF", ACCENT_BLUE
                lbl_fg = "#64748B"
            pad_h = int(round(9 * z_scale))
            f_sz = int(round(11 * z_scale))
            self.db_combo.setStyleSheet(
                f"QComboBox {{ background-color: {c_bg}; color: {c_fg}; border: 1px solid {c_bd}; border-radius: 7px; padding: 0 {pad_h}px; font-size: {f_sz}px; font-weight: 600; }}"
                f"QComboBox:hover {{ border: 1px solid {ACCENT_BLUE}; }}"
                f"QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: {int(round(18 * z_scale))}px; border: none; }}"
                f"QComboBox::down-arrow {{ image: none; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid {lbl_fg}; margin-right: 6px; }}"
                f"QComboBox QAbstractItemView {{ background-color: {c_pop}; color: {c_fg}; border: 1px solid {c_bd}; selection-background-color: {c_sel}; selection-color: #FFFFFF; outline: none; padding: 2px; }}"
            )
        if hasattr(self, "db_toggle_btn"):
            db_vis = self.db_bar_widget.isVisible() if hasattr(self, "db_bar_widget") else True
            self.db_toggle_btn.setText("DB")
            db_fg = "#FFFFFF" if db_vis else ic_color
            db_bg = ACCENT_BLUE if db_vis else btn_bg
            self.db_toggle_btn.setStyleSheet(f"background-color: {db_bg}; color: {db_fg}; border: none; border-radius: 7px; font-size: {int(round(10 * z_scale))}px; font-weight: 800;")
        for b_hdr in (self.db_toggle_btn, self.slider_toggle_btn, self.theme_btn, self.menu_btn, self.zoom_btn, self.pin_btn):
            b_hdr.setFixedSize(hdr_sz, hdr_sz)
            b_hdr.setIconSize(QSize(int(round(19 * z_scale)), int(round(19 * z_scale))))

        inp_h = int(round(36 * z_scale))
        if hasattr(self, "search_input"):
            self.search_input.setFixedHeight(inp_h)
        off_fg = "#F8FAFC" if self.dark_mode else "#334155"
        if hasattr(self, "opt_layout"):
            self.opt_layout.setSpacing(10 if z_scale < 1.0 else 12)
        if hasattr(self, "folder_chk") and self._current_scope_key() != "PT_Import":
            self.folder_chk.setText("フォルダ名" if z_scale < 1.0 else "フォルダ名も含める")
        if hasattr(self, "meta_chk") and self._current_scope_key() != "PT_Import":
            self.meta_chk.setText("メタデータ" if z_scale < 1.0 else "メタデータを含める")
        if hasattr(self, "main_panel"):
            m_min = self._safe_main_min_w(z_scale)
            self.main_panel.setMinimumWidth(m_min)
            if hasattr(self, "right_shell"):
                self.right_shell.setMinimumWidth(m_min + int(round(22 * z_scale)))
        if hasattr(self, "drawer_panel"):
            self.drawer_panel.setMinimumWidth(self._safe_drawer_min_w(z_scale))
            if self.drawer_open and hasattr(self, "main_hsplitter"):
                dw = int(round(self.drawer_base_w * z_scale))
                rem = max(self._safe_main_min_w(z_scale), self.main_hsplitter.width() - dw - 8)
                self.main_hsplitter.setSizes([dw, rem])
        if hasattr(self, "main_hsplitter"):
            self.main_hsplitter.setStyleSheet("QSplitter::handle { background-color: transparent; } QSplitter::handle:hover { background-color: rgba(74, 163, 240, 0.35); border-radius: 3px; margin: 14px 2px; }")
        if hasattr(self, "drawer_splitter"):
            self.drawer_splitter.setStyleSheet("QSplitter::handle { background-color: transparent; } QSplitter::handle:hover { background-color: rgba(74, 163, 240, 0.35); border-radius: 3px; margin: 2px 14px; }")
        if hasattr(self, "drawer_tab_btn"):
            tw = int(round(16 * z_scale))
            self.drawer_tab_btn.setFixedWidth(tw)
            self.drawer_tab_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
            self.drawer_tab_btn.setText("▶" if self.drawer_open else "◀")
            self.drawer_tab_btn.setStyleSheet(f"background-color: {btn_bg}; color: {off_fg}; border: none; border-radius: {int(round(6 * z_scale))}px; font-size: {int(round(10 * z_scale))}px; font-weight: bold; padding: 0px;")
        for small_b in (getattr(self, "fav_add_btn", None), getattr(self, "rank_toggle_btn", None)):
            if small_b is not None:
                small_b.setStyleSheet(f"padding: {int(round(2 * z_scale))}px {int(round(6 * z_scale))}px; font-size: {int(round(10 * z_scale))}px;")

        if hasattr(self, "mic_btn"):
            self.mic_btn.setFixedSize(inp_h, inp_h)
            self.mic_btn.setIconSize(QSize(int(round(21 * z_scale)), int(round(21 * z_scale))))

        daw_widths = {
            "SM": int(round(40 * z_scale)),
            "REAPER": int(round(60 * z_scale)),
            "PT": int(round(76 * z_scale)),
            "Soundly": int(round(58 * z_scale)),
        }
        daw_fs = int(round(11 * z_scale))
        for k, btn in self.daw_btns.items():
            if k == "PT":
                btn.setText(f"PT:{self.pt_mode} ⇄" if self.target_daw == "PT" else "PT")
                btn.setToolTip("クリックで PT:Import（ファイル名＋フォルダ） ⇔ PT:WS（ファイル名＋メタデータ） を切替")
            btn.setFixedWidth(daw_widths.get(k, 50))
            apply_soft_shadow(btn, self.dark_mode)
            if k == self.target_daw:
                bg_c, fg_c = DAW_STYLES[k]
                btn.setStyleSheet(f"background-color: {bg_c}; color: {fg_c}; border-radius: {int(round(8 * z_scale))}px; padding: {int(round(5 * z_scale))}px 0px; font-size: {daw_fs}px; font-weight: bold;")
            else:
                btn.setStyleSheet(f"background-color: {btn_bg}; color: {off_fg}; border-radius: {int(round(8 * z_scale))}px; padding: {int(round(5 * z_scale))}px 0px; font-size: {daw_fs}px; font-weight: bold;")

        self._apply_footer_and_mic_styles(z_scale, btn_bg, off_fg, ic_color)
        self._update_minimum_window_size()
        if hasattr(self, '_refresh_drawer_lists'):
            self._refresh_drawer_lists()

    def _apply_footer_and_mic_styles(self, z_scale: float, btn_bg: str, off_fg: str, ic_color: str):
        """下部OR/ANDセグメント・送信ボタン・マイクボタンのスタイルをズーム倍率に合わせて適用する"""
        for b in (self.action_btn, self.exec_btn, self.learn_btn, self.clear_btn, self.or_btn, self.and_btn):
            apply_soft_shadow(b, self.dark_mode)

        self.or_btn.setFixedWidth(int(round(76 * z_scale)))
        self.and_btn.setFixedWidth(int(round(88 * z_scale)))
        seg_r, seg_py, seg_px, seg_fs = int(round(7 * z_scale)), int(round(5 * z_scale)), int(round(8 * z_scale)), int(round(11 * z_scale))
        seg_dim = f"border-radius: {seg_r}px; padding: {seg_py}px {seg_px}px; font-size: {seg_fs}px;"
        dis_bg = "#32363F" if self.dark_mode else "#DCE1E8"
        dis_fg = "#5A6270" if self.dark_mode else "#9CA3AF"
        pt_and_bg = "#6B3846" if self.dark_mode else "#FDA4AF"
        pt_and_fg = "#D1A3B0" if self.dark_mode else "#881337"

        if self.target_daw == "PT":
            self.or_btn.setEnabled(False)
            self.and_btn.setEnabled(False)
            self.or_btn.setText("OR (広げる)")
            self.and_btn.setText("AND (PT固定)")
            self.or_btn.setStyleSheet(f"background-color: {dis_bg}; color: {dis_fg}; {seg_dim}")
            self.and_btn.setStyleSheet(f"background-color: {pt_and_bg}; color: {pt_and_fg}; {seg_dim} font-weight: bold;")
        else:
            self.or_btn.setEnabled(True)
            self.and_btn.setEnabled(True)
            self.or_btn.setText("OR (広げる)")
            self.and_btn.setText("AND (絞る)")
            cur_l = self.daw_logic.get(self.target_daw, "OR")
            or_on = f"background-color: {'#38BDF8' if self.dark_mode else '#0284C7'}; color: {'#0F172A' if self.dark_mode else '#FFFFFF'}; {seg_dim} font-weight: bold;"
            and_on = f"background-color: {'#FB7185' if self.dark_mode else '#E85D75'}; color: {'#1E1B1E' if self.dark_mode else '#FFFFFF'}; {seg_dim} font-weight: bold;"
            off_st = f"background-color: {btn_bg}; color: {off_fg}; {seg_dim}"
            self.or_btn.setStyleSheet(or_on if cur_l == "OR" else off_st)
            self.and_btn.setStyleSheet(and_on if cur_l == "AND" else off_st)

        full_daw = DAW_DISPLAY_NAMES.get(self.target_daw, "Soundminer")
        exec_bg, exec_fg = DAW_STYLES.get(self.target_daw, (ACCENT_BLUE, "#FFFFFF"))
        ex_r, ex_py, ex_px, ex_fs = int(round(9 * z_scale)), int(round(7 * z_scale)), int(round(12 * z_scale)), int(round(12 * z_scale))
        self.exec_btn.setIconSize(QSize(int(round(14 * z_scale)), int(round(14 * z_scale))))
        self.exec_btn.setStyleSheet(f"background-color: {exec_bg}; color: {exec_fg}; border-radius: {ex_r}px; padding: {ex_py}px {ex_px}px; font-size: {ex_fs}px; font-weight: bold;")

        act_r, act_py, act_px, act_fs = int(round(8 * z_scale)), int(round(5 * z_scale)), int(round((4 if z_scale < 1.0 else 8) * z_scale)), int(round(11 * z_scale))
        self.action_btn.setMinimumWidth(0)
        self.action_btn.setMaximumWidth(16777215)
        self.action_btn.setIconSize(QSize(int(round(14 * z_scale)), int(round(14 * z_scale))))
        if self.action_mode == "PASTE":
            self.action_btn.setIcon(make_vector_icon("bolt", "#FFFFFF"))
            self.action_btn.setText("自動ペースト")
            self.action_btn.setStyleSheet(f"background-color: {ACCENT_BLUE}; color: #FFFFFF; border-radius: {act_r}px; padding: {act_py}px {act_px}px; font-size: {act_fs}px; font-weight: bold;")
            self.exec_btn.setIcon(make_vector_icon("bolt", "#FFFFFF"))
            self.exec_btn.setText(f"{full_daw}へ自動送信 ({self.send_shortcut})")
        else:
            self.action_btn.setIcon(make_vector_icon("bolt", ic_color))
            self.action_btn.setText("コピーのみ")
            self.action_btn.setStyleSheet(f"background-color: {btn_bg}; color: {off_fg}; border-radius: {act_r}px; padding: {act_py}px {act_px}px; font-size: {act_fs}px; font-weight: bold;")
            self.exec_btn.setIcon(make_vector_icon("bolt", "#FFFFFF"))
            self.exec_btn.setText(f"クリップボードへコピー ({self.send_shortcut})")

        if hasattr(self, "mic_btn"):
            apply_soft_shadow(self.mic_btn, self.dark_mode)
            if self.is_recording:
                self.mic_btn.setStyleSheet("background-color: #EF4444; border: none; border-radius: 9px;")
                self.mic_btn.setIcon(make_vector_icon("mic", "#FFFFFF"))
            else:
                self.mic_btn.setStyleSheet(f"background-color: {btn_bg}; border: none; border-radius: 9px;")
                self.mic_btn.setIcon(make_vector_icon("mic", ic_color))

    # ------------------------------------------
    # 候補検索・共起抽出・確定トークン操作
    # ------------------------------------------
    def _get_word_count(self, tok: str) -> int:
        tl = tok.strip().lower()
        if not tl:
            return 0
        inc_fd = bool(getattr(self, "include_folder", True))
        inc_mt = bool(getattr(self, "include_meta", True))
        memo = getattr(self, "_wc_memo", None)
        if memo is None:
            memo = {}
            self._wc_memo = memo
        mk = (tl, inc_fd, inc_mt)
        if mk in memo:
            return memo[mk]

        fn_d = self.index_data.get("fn_counts", {})
        fd_d = self.index_data.get("folder_counts", {}) if inc_fd else {}
        mt_d = self.index_data.get("meta_counts", {}) if inc_mt else {}
        wdocs = self.index_data.get("word_docs", {})

        def _single_cnt(w: str) -> int:
            if w in wdocs:
                return len(wdocs[w])
            return max(fn_d.get(w, 0), fd_d.get(w, 0), mt_d.get(w, 0))

        if len(tl) < 2:
            res = _single_cnt(tl)
            memo[mk] = res
            return res

        # 全語彙の2文字N-gram索引をキャッシュして部分一致語彙を漏れなく合算（短い語 >= 長い語を保証）
        all_bg = getattr(self, "_full_vocab_bigram_idx", None)
        if all_bg is None:
            all_bg = defaultdict(list)
            for vk in self._all_index_vocab():
                vl = vk.lower()
                if len(vl) >= 2:
                    seen_b = set()
                    for i in range(len(vl) - 1):
                        bg = vl[i:i+2]
                        if bg not in seen_b:
                            seen_b.add(bg)
                            all_bg[bg].append(vl)
            self._full_vocab_bigram_idx = all_bg

        nk = to_katakana(tl).lower() if not tl.isascii() else ""
        cands = list(all_bg.get(tl[:2], []))
        if nk and nk[:2] != tl[:2]:
            cands.extend(all_bg.get(nk[:2], []))

        merged_docs = set()
        extra_cnt = 0
        seen_v = set()
        for vl in cands:
            if vl in seen_v:
                continue
            seen_v.add(vl)
            if tl in vl or (nk and nk in vl):
                if vl in wdocs:
                    merged_docs.update(wdocs[vl])
                else:
                    extra_cnt += _single_cnt(vl)

        res = max(_single_cnt(tl), len(merged_docs) + extra_cnt)
        memo[mk] = res
        return res


    def _jp_to_romaji_all(self, jp_text: str) -> set:
        variants = set()
        if not jp_text or jp_text.isascii():
            return variants
        for r in kana_to_romaji_variants(jp_text):
            variants.add(r.lower())
        rd = get_japanese_reading(jp_text)
        if rd and rd != jp_text:
            for r in kana_to_romaji_variants(rd):
                variants.add(r.lower())
        cf_r = _macos_kanji_to_romaji(jp_text)
        if len(cf_r) >= 2:
            variants.add(cf_r)
        return variants

    def _all_index_vocab(self) -> set:
        v = getattr(self, "_cached_all_vocab_set", None)
        if v is None:
            v = (
                set(self.index_data.get("fn_counts", {}).keys())
                | set(self.index_data.get("folder_counts", {}).keys())
                | set(self.index_data.get("meta_counts", {}).keys())
            )
            self._cached_all_vocab_set = v
        return v

    def _dedup_kana_candidates(self, items: list, raw_q: str) -> list:
        q_low = (raw_q or "").strip().lower()
        seen = {}
        order = []
        for tok, cnt in items:
            nk = to_katakana(tok).lower()
            if nk not in seen:
                seen[nk] = (tok, cnt)
                order.append(nk)
            else:
                prev_tok, prev_cnt = seen[nk]
                best_cnt = max(prev_cnt, cnt)
                if tok.lower() == q_low or (prev_tok.lower() != q_low and tok == to_katakana(tok) and prev_tok != to_katakana(prev_tok)):
                    seen[nk] = (tok, best_cnt)
                else:
                    seen[nk] = (prev_tok, best_cnt)
        return [seen[k] for k in order]

    def _get_fast_ja_pool(self, q_str: str) -> list:
        jmap = getattr(self, "_fast_ja_pmap", None)
        if jmap is None:
            jmap = defaultdict(list)
            for vk in self._all_index_vocab():
                if not vk:
                    continue
                vl = vk.lower()
                jmap[vl[0]].append(vk)
                if len(vl) >= 2:
                    jmap[vl[:2]].append(vk)
                if not vl.isascii():
                    nk = to_katakana(vl).lower()
                    if nk:
                        jmap[nk[0]].append(vk)
                        if len(nk) >= 2:
                            jmap[nk[:2]].append(vk)
            self._fast_ja_pmap = jmap
        ql = (q_str or "").strip().lower()
        if not ql:
            return []
        nk_q = to_katakana(ql).lower()
        out = []
        k1 = ql[:2] if len(ql) >= 2 else ql[:1]
        out.extend(jmap.get(k1, []))
        if nk_q and nk_q != ql:
            k2 = nk_q[:2] if len(nk_q) >= 2 else nk_q[:1]
            out.extend(jmap.get(k2, []))
        return out

    def _ensure_unified_dict(self, force: bool = False):
        from sfx_engine import UnifiedDictIndex
        udi = getattr(self, "_unified_dict", None)
        if udi is None:
            st_cache = STORAGE_DIR / "dict_index_cache.pkl"
            bd_cache = _BUNDLE_DIR / "dict_index_cache.pkl"
            if not st_cache.exists() and bd_cache.exists():
                try:
                    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bd_cache, st_cache)
                except Exception:
                    pass
            udi = UnifiedDictIndex(cache_path=str(st_cache))
            self._unified_dict = udi
        base_d = getattr(self, "base_dict", None) or getattr(self, "dict_data", None) or {}
        user_d = getattr(self, "user_dict", None) or getattr(self, "user_custom", None) or {}
        udi.build(base_d, user_d, force=force)
        if hasattr(self, "en_to_ja") and isinstance(self.en_to_ja, dict):
            self.en_to_ja.update(udi.en_to_ja)
        if hasattr(self, "ja_to_en") and isinstance(self.ja_to_en, dict):
            for jk, evs in udi.ja_to_en.items():
                cur = self.ja_to_en.setdefault(jk, [])
                seen = set(cur)
                for ew in evs:
                    if ew not in seen:
                        cur.append(ew)
                        seen.add(ew)
        return udi

    def _find_candidates(self, text: str):
        q = (text or "").strip()
        if not q: return []
        cache = self.__dict__.setdefault("_cache__find_candidates", {})
        if q in cache: return cache[q]
        res = self._ensure_unified_dict().query(q)
        ql, is_asc = q.lower(), res["is_ascii"]
        tiered, seen = [], set()
        from sfx_engine import singularize_en_candidates as _sing_en
        def push(t, w):
            ws = (w or "").strip()
            if not ws:
                return
            wl = ws.lower()
            if wl not in seen:
                seen.add(wl)
                tiered.append((t, ws))
            if t <= 2 and wl.isascii():
                for sg in _sing_en(wl):
                    if sg not in seen:
                        seen.add(sg)
                        tiered.append((t, sg))
        for w in res["exact_en"] + res["exact_ja"]: push(0, w)
        push(0, ql if is_asc else q)
        for w in res["translated_en"] + res["translated_ja"]: push(1, w)
        for w in res["prefix_en"] + res["prefix_ja"]: push(2, w)
        if is_asc and len(ql) >= 2:
            vs = getattr(self, "_sorted_local_vocab", None)
            if vs is None:
                vset = set()
                for a in ("fn_counts", "folder_counts", "meta_counts", "wdocs"):
                    d = getattr(self, a, None)
                    if isinstance(d, dict): vset.update(k for k in d if isinstance(k, str) and len(k) >= 2)
                vs = self._sorted_local_vocab = sorted(vset)
            import bisect
            i, added = bisect.bisect_left(vs, ql), 0
            while i < len(vs) and added < 40 and vs[i].startswith(ql):
                push(2, vs[i]); added += 1; i += 1
        for w in res["synonyms_en"]: push(3, w)
        _t1_en = [w_t.lower() for t_lvl, w_t in tiered if t_lvl == 1 and w_t.isascii()]
        for _ew in _t1_en:
            for _syn in self.en_synonyms.get(_ew, [])[:10]:
                push(3, _syn)
        if len([1 for t_lvl, _ in tiered if t_lvl >= 1]) < 4 and hasattr(self, "_get_cooccurrence_items"):
            for _ew in _t1_en[:2]:
                for _co_w, _ in self._get_cooccurrence_items(_ew)[:8]:
                    push(3, _co_w)
        for t_lvl, w_t in list(tiered):
            if t_lvl == 1 and w_t.isascii():
                for syn in self.en_synonyms.get(w_t.lower(), [])[:8]:
                    push(3, syn)
        scored, sk = [], set()
        user_j2e = (getattr(self, "user_dict", None) or {}).get("ja_to_en", {})
        manual_lows = {str(k).lower() for k in user_j2e.keys()}
        for vs in user_j2e.values():
            if isinstance(vs, list):
                manual_lows.update(str(v).lower() for v in vs)
        for t, w in tiered[:150]:
            hk = "".join(chr(ord(c) - 0x60) if 0x30A1 <= ord(c) <= 0x30F6 else c for c in w.lower())
            if hk in sk and t >= 2: continue
            sk.add(hk)
            cnt = self._get_word_count(w)
            if cnt <= 0 and w.lower() not in manual_lows:
                continue
            scored.append((t, -cnt, w, cnt))
        scored.sort(key=lambda x: (x[0], x[1], len(x[2]), x[2]))
        out = [(w, c) for _, _, w, c in scored[:60]]
        if len(cache) > 512: cache.clear()
        cache[q] = out
        return out

    def _on_text_changed(self, text: str):
        self.focused_chip_idx = -1
        if text.strip():
            self._override_bg_query = ""
            self.active_group_seed = text.strip()
            self._update_suggestions(text)
        else:
            if hasattr(self, "_debounce_bg_timer"):
                self._debounce_bg_timer.stop()
            QTimer.singleShot(30, lambda: self._update_suggestions(self.search_input.text()))

    def _on_input_return(self):
        self._last_commit_time = time.time()
        if self.enable_spellcheck and getattr(self.search_input, "correction_hint", ""):
            self._accept_prediction_or_spell(only_spell=True)
        raw = self.search_input.text().strip()
        if raw:
            for raw_part in raw.replace("　", " ").split(" "):
                part = raw_part.lower() if raw_part.isascii() else raw_part
                if part and part.lower() not in {s.lower() for s in self.selected_tokens}:
                    self.selected_tokens.append(part)
                    sc = self.user_dict.setdefault("adopt_scores", {})
                    sc[part] = sc.get(part, 0) + 1
            hist = self.user_dict.setdefault("recent_history", [])
            for p_tok in raw.replace("　", " ").split(" "):
                if p_tok:
                    if p_tok in hist:
                        hist.remove(p_tok)
                    hist.insert(0, p_tok)
            del hist[MAX_HISTORY_ITEMS:]
            USER_DICT_FILE.write_text(json.dumps(self.user_dict, ensure_ascii=False, indent=2), encoding="utf-8")
            self._refresh_drawer_lists()
            self.active_group_seed = raw
            self.search_input.clear()
            self._rebuild_active_chips()
            self._refresh_preview()
            self._update_suggestions("")
        elif self.send_shortcut == "Return":
            self.search_input.clearFocus()

    def _clear_suggest_area(self):
        while self.suggest_vbox.count():
            item = self.suggest_vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.chip_buttons.clear()
        self.chip_tokens.clear()

    def _is_and_mode(self) -> bool:
        return self.target_daw == "PT" or self.daw_logic.get(self.target_daw, "OR") == "AND"

    def _get_display_count(self, token: str) -> int:
        base_c = self._get_word_count(token)
        if not self._is_and_mode() or not self.selected_tokens:
            return base_c
        w_docs = self.index_data.get("word_docs", {})
        if not w_docs:
            return base_c
        common_ids = None
        for anc in self.selected_tokens:
            ids = set(w_docs.get(anc.lower(), []) or w_docs.get(anc, []))
            common_ids = ids if common_ids is None else (common_ids & ids)
        if not common_ids:
            return 0
        cand_ids = set(w_docs.get(token.lower(), []) or w_docs.get(token, []))
        return len(common_ids & cand_ids)

    def _format_chip_parts(self, tok: str, is_related: bool = False, setting_key: str = None):
        """メイン単語と[翻訳]ヒントを統一ルールで返す"""
        key = setting_key or ("show_related_hint" if is_related else "show_candidate_hint")
        show_hint = self.settings.value(key, True, type=bool)
        if not show_hint:
            return tok, ""
        if tok.isascii():
            tl_k = tok.lower()
            n_txt = getattr(self, "word_nuances", {}).get(tl_k, "").strip()
            if n_txt and len(n_txt) <= 12:
                return tok, f"[{n_txt}]"
            ja_h = [j for j in self.en_to_ja.get(tl_k, []) if 1 <= len(j) <= 5][:1]
            return tok, (f"[{ja_h[0]}]" if ja_h else "")
        nk_t = to_katakana(tok).lower()
        en_h = [e for e in self.ja_to_en.get(nk_t, []) if e.isascii()][:1]
        if not en_h:
            en_h = [e for e in self.ja_to_en.get(tok.lower(), []) if e.isascii()][:1]
        return tok, (f"[{en_h[0]}]" if en_h else "")

    def _add_suggest_section(self, title_text: str, items: list, is_related: bool = False):
        if not items:
            return
        lbl = QLabel(title_text)
        lbl.setObjectName("RelSectionTitle" if is_related else "SectionTitle")
        self.suggest_vbox.addWidget(lbl)
        wrap = QWidget()
        flow = FlowLayout(wrap, margin=2, spacing=6)
        is_and = self._is_and_mode()
        cnt_col = ("#FDA4AF" if self.dark_mode else "#BE123C") if is_and else ("#7DD3FC" if self.dark_mode else "#0369A1")
        for raw_label, tok in items:
            w_part = raw_label.rsplit(" (", 1)[0] if " (" in raw_label else raw_label
            show_hint = self.settings.value("show_related_hint", True, type=bool) if is_related else self.settings.value("show_candidate_hint", True, type=bool)
            if not show_hint:
                if " [" in w_part:
                    w_part = w_part.split(" [", 1)[0]
            elif " [" not in w_part:
                if tok.isascii():
                    tl_k = tok.lower()
                    n_txt = getattr(self, "word_nuances", {}).get(tl_k, "").strip()
                    if n_txt and len(n_txt) <= 12:
                        w_part = f"{w_part} [{n_txt}]"
                    else:
                        ja_h = [j for j in self.en_to_ja.get(tl_k, []) if 1 <= len(j) <= 5][:1]
                        if ja_h:
                            w_part = f"{w_part} [{ja_h[0]}]"
                else:
                    nk_t = to_katakana(tok).lower()
                    en_h = [e for e in self.ja_to_en.get(nk_t, []) if e.isascii()][:1]
                    if not en_h:
                        en_h = [e for e in self.ja_to_en.get(tok.lower(), []) if e.isascii()][:1]
                    if en_h:
                        w_part = f"{w_part} [{', '.join(en_h)}]"
            disp_c = self._get_display_count(tok)
            has_docs = bool(self.index_data.get("word_docs"))
            c_part = f"({disp_c:,})" if (is_and and self.selected_tokens and has_docs) else (f"({disp_c:,})" if disp_c > 0 else "")
            is_dark_now = bool(getattr(self, "is_dark", False) or getattr(self, "dark_mode", False) or str(getattr(self, "current_theme", "") or getattr(self, "theme", "") or self.settings.value("theme", "") or self.settings.value("dark_mode", "")).lower() in ("dark", "true", "1"))
            hint_col = "#CBD5E1" if is_dark_now else "#5A6577"
            if " [" in w_part:
                base_w, h_part = w_part.split(" [", 1)
                h_part = f"[{h_part}"
            else:
                base_w, h_part = w_part, ""
            btn = RichTagChip(base_w, c_part, cnt_col, hint_str=h_part, hint_color=hint_col)
            btn.setObjectName("RelChip" if is_related else "TagChip")
            btn.setCursor(Qt.PointingHandCursor)
            nuance_txt = getattr(self, "word_nuances", {}).get(tok.lower(), "")
            if nuance_txt:
                pass
            pass
            btn.clicked.connect(lambda checked=False, t=tok: self._on_chip_clicked(t))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(lambda pos, t=tok, b=btn: self._show_cand_chip_menu(b, pos, t))
            flow.addWidget(btn)
            self.chip_buttons.append(btn)
            self.chip_tokens.append(tok)
        self.suggest_vbox.addWidget(wrap)

    def _get_cooccurrence_items(self, preview_anchors: list = None) -> list:
        if not getattr(self, "selected_tokens", []) and preview_anchors and all((len(str(x).strip()) <= 1 and str(x).strip().isascii()) for x in preview_anchors):
            return []
        _ck = (tuple(preview_anchors) if isinstance(preview_anchors, (list, set)) else preview_anchors, tuple(getattr(self, "selected_tokens", [])), getattr(self, "precision_pct", 50), getattr(self, "rel_limit", 15), bool(getattr(self, "include_folder", True)), bool(getattr(self, "include_meta", True)))
        if not hasattr(self, "_cache__get_cooccurrence_items"):
            self._cache__get_cooccurrence_items = {}
        if _ck in self._cache__get_cooccurrence_items:
            return self._cache__get_cooccurrence_items[_ck]
        anchors = list(self.selected_tokens)
        if preview_anchors:
            for pa in preview_anchors:
                if pa and pa.lower() not in {a.lower() for a in anchors}:
                    anchors.append(pa)
        if not anchors:
            _r = []
            if len(self._cache__get_cooccurrence_items) > 256: self._cache__get_cooccurrence_items.clear()
            self._cache__get_cooccurrence_items[_ck] = _r
            return _r
        co_src = self.index_data.get("co_all", {})
        w_docs = self.index_data.get("word_docs", {})
        sel_lows = {s.lower() for s in anchors}
        co_scores = defaultdict(int)

        for rev_i, anc in enumerate(reversed(anchors)):
            boost = 1.8 if (rev_i == 0 and len(anchors) >= 2) else 1.0
            lookup_keys = [anc.lower(), anc] + [e.lower() for e in self.ja_to_en.get(to_katakana(anc).lower(), [])]
            anc_doc_ids = set()
            for lk in dict.fromkeys(lookup_keys):
                for idx, cw in enumerate(co_src.get(lk, [])):
                    if cw.lower() not in sel_lows:
                        co_scores[cw.lower()] += int(max(1, MAX_CO_ITEMS - idx) * boost)
                if lk in w_docs:
                    anc_doc_ids.update(w_docs[lk])

            if anc_doc_ids and len(co_scores) < MAX_CO_ITEMS:
                for cand_w, c_ids in w_docs.items():
                    if cand_w in sel_lows or len(cand_w) < 2:
                        continue
                    overlap = len(anc_doc_ids & set(c_ids))
                    if overlap > 0:
                        co_scores[cand_w] += overlap * 10

        rel = []
        for cw, sc in co_scores.items():
            if cw.lower() in LOW_WEIGHT_NOISE_WORDS:
                continue
            cnt = self._get_word_count(cw)
            if cnt > 0:
                rel.append((cw, cnt, sc))
        rel.sort(key=lambda x: (x[2], x[1]), reverse=True)
        out = []
        for cw, cnt, _ in rel[:self.rel_limit]:
            _nw = getattr(self, "word_nuances", {}).get(cw.lower(), "").strip()
            if _nw and len(_nw) <= 12:
                hints = [_nw]
            else:
                hints = [j for j in self.en_to_ja.get(cw.lower(), []) if 1 <= len(j) <= 5][:1]
            out.append((f"{cw}{f' [{hints[0]}]' if hints else ''} ({cnt:,})", cw))
        _r = out
        if len(self._cache__get_cooccurrence_items) > 256: self._cache__get_cooccurrence_items.clear()
        self._cache__get_cooccurrence_items[_ck] = _r
        return _r
    def _on_async_suggestions_ready(self, req_id: int, raw_q: str, cands: list, cooc: list):
        if req_id != getattr(self, "_bg_req_id", 0):
            return
        _expected_q = self.search_input.text().strip() or getattr(self, "_override_bg_query", "")
        if raw_q != _expected_q:
            return
        self._precomputed_async = (raw_q, cands, cooc, (tuple(self.selected_tokens), getattr(self, 'precision_pct', 50), getattr(self, 'rel_limit', 15)))
        self._update_suggestions(_expected_q)

    def _launch_single_bg_worker(self):
        _q_clean = self.search_input.text().strip() or getattr(self, "_override_bg_query", "")
        if not _q_clean and not getattr(self, "selected_tokens", []):
            return
        self._bg_req_id = getattr(self, "_bg_req_id", 0) + 1
        _w = SuggestWorker(self, self._bg_req_id, _q_clean, list(self.selected_tokens))
        self._bg_workers = [_w]
        _w.start()


    def _update_suggestions(self, raw_text: str):
        _pre = getattr(self, "_precomputed_async", None)
        _q_clean = (raw_text or "").strip()
        if _q_clean and not getattr(self, "selected_tokens", []):
            self._initial_manual_query = _q_clean
        if _q_clean or getattr(self, 'selected_tokens', []):
            _cur_state = (tuple(self.selected_tokens), getattr(self, 'precision_pct', 50), getattr(self, 'rel_limit', 15))
            if not _pre or _pre[0] != _q_clean or len(_pre) < 4 or _pre[3] != _cur_state:
                if not hasattr(self, "_debounce_bg_timer"):
                    self._debounce_bg_timer = QTimer(self)
                    self._debounce_bg_timer.setSingleShot(True)
                    self._debounce_bg_timer.timeout.connect(self._launch_single_bg_worker)
                self._debounce_bg_timer.start(120)
                return
        self._clear_suggest_area()
        if not _q_clean and not getattr(self, "selected_tokens", []):
            self.active_group_seed = ""
            self._last_search_snapshot = None
            self._add_suggest_section("候補・紐付け単語（キーワードを入力して検索）", [])
            return
        parts = [p for p in raw_text.replace("　", " ").split(" ") if p]
        last_word = parts[-1] if parts else ""
        combined_word = "".join(parts) if len(parts) >= 2 else ""
        seed = last_word if last_word else self.active_group_seed
        if seed:
            cands = (_pre[1] if getattr(self, "_precomputed_async", None) and self._precomputed_async[0] == _q_clean else self._find_candidates(seed))
            context_parts = [x for x in (self.selected_tokens + parts) if len(x) >= 1]
            if len(context_parts) >= 2:
                all_vocab = set(self.index_data.get("fn_counts", {}).keys()) | (set(self.index_data.get("meta_counts", {}).keys()) if self.include_meta else set()) | set(self.ja_to_en.keys())
                combo_hits = [(w, self._get_word_count(w)) for w in all_vocab if w not in self.selected_tokens and all(cp.lower() in w.lower() or to_katakana(cp) in to_katakana(w) for cp in context_parts)]
                if combined_word:
                    for et, ec in (_pre[1] if getattr(self, "_precomputed_async", None) and self._precomputed_async[0] == _q_clean else self._find_candidates(combined_word)):
                        if et not in {x[0] for x in combo_hits}:
                            combo_hits.append((et, ec))
                combo_hits.sort(key=lambda x: x[1], reverse=True)
                seen_t = {t for t, _ in cands}
                for et, ec in reversed(combo_hits[:10]):
                    if et not in seen_t:
                        cands.insert(0, (et, ec))
                        seen_t.add(et)
            syn_items = [(f"{t} ({c:,})" if c > 0 else t, t) for t, c in cands]
            if _q_clean and syn_items:
                self._last_search_snapshot = (seed, list(syn_items))
                if not getattr(self, "selected_tokens", []):
                    self._initial_search_snapshot = (seed, list(syn_items))
            if syn_items:
                self._add_suggest_section(f"「{seed}」の候補・紐付け単語（件数順）", syn_items)
            elif last_word:
                if not getattr(self, "selected_tokens", []):
                    self._initial_search_snapshot = (last_word, [])
                if (not last_word.isascii() and len(last_word) >= 2) or (last_word.isascii() and len(last_word) >= 3):
                    self.last_failed_query, self.last_failed_time = last_word, time.time()
                self._add_suggest_section("一致候補なし（Returnで手入力確定）", [(f"そのまま確定: {last_word}", last_word)])
            preview_anc = [last_word] if (not self.selected_tokens and last_word) else []
            if self.selected_tokens or preview_anc:
                sec_title = "一緒に使われやすい関連語（絞り込み・組み合わせ）" if self.selected_tokens else f"「{last_word}」とよく組み合わされる関連語（先読み）"
                self._add_suggest_section(sec_title, (_pre[2] if (_q_clean and getattr(self, "_precomputed_async", None) and self._precomputed_async[0] == _q_clean) else (_pre[2] if getattr(self, "_precomputed_async", None) and self._precomputed_async[0] == _q_clean else self._get_cooccurrence_items(preview_anc))), is_related=True)
        else:
            self._add_suggest_section("候補・紐付け単語（キーワードを入力して検索）", [])
        self.suggest_vbox.addStretch()

    def _on_chip_clicked(self, token: str):
        self._override_bg_query = ""
        self._precomputed_async = None
        scores = self.user_dict.setdefault("adopt_scores", {})
        scores[token] = scores.get(token, 0) + 1
        if self.last_failed_query and (time.time() - self.last_failed_time) < 25.0 and self.last_failed_query != token:
            pk = f"{self.last_failed_query}->{token}"
            self.fail_repeat_count[pk] = self.fail_repeat_count.get(pk, 0) + 1
            if self.fail_repeat_count[pk] >= 2:
                for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
                    lst = d_obj.setdefault("ja_to_en", {}).setdefault(self.last_failed_query, [])
                    if token not in lst:
                        lst.append(token)
                    f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                self._rebuild_lookup_tables()
                self._flash_status(f"学習登録: {self.last_failed_query} → {token}")
            self.last_failed_query = ""
        hist = self.user_dict.setdefault("recent_history", [])
        if token in hist:
            hist.remove(token)
        hist.insert(0, token)
        del hist[MAX_HISTORY_ITEMS:]
        USER_DICT_FILE.write_text(json.dumps(self.user_dict, ensure_ascii=False, indent=2), encoding="utf-8")
        self._refresh_drawer_lists()
        if token not in self.selected_tokens:
            self.selected_tokens.append(token)
        self.active_group_seed = token
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.preedit_str = ""
        self.search_input.set_hints("", "")
        self.search_input.blockSignals(False)
        self._rebuild_active_chips()
        self._refresh_preview()
        self._update_suggestions("")
        self.search_input.setFocus()

    def _build_query_string(self) -> str:
        tokens = list(self.selected_tokens)
        raw = self.search_input.text().strip()
        if raw and not tokens:
            tokens.append(raw)
        if not tokens:
            return ""
        logic = "AND" if self.target_daw == "PT" else self.daw_logic.get(self.target_daw, "OR")
        if logic == "OR":
            return ", ".join(tokens) if self.target_daw == "SM" else " OR ".join(tokens)
        return " ".join(tokens)

    def _remove_token(self, token: str):
        if token in self.selected_tokens:
            self.selected_tokens.remove(token)
            self._rebuild_active_chips()
            self._refresh_preview()
            cur_txt = self.search_input.text()
            snap = getattr(self, "_last_search_snapshot", None)
            if not self.selected_tokens and not cur_txt.strip() and snap:
                self.active_group_seed = ""
                self._clear_suggest_area()
                snap_seed, snap_items = snap
                self._add_suggest_section(f"「{snap_seed}」の候補・紐付け単語（再選択）", snap_items)
                self.suggest_vbox.addStretch()
                return
            self._update_suggestions(cur_txt)

    def _rebuild_active_chips(self):
        while self.active_chips_layout.count():
            item = self.active_chips_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for t in self.selected_tokens:
            btn = QPushButton(f"{t} ×")
            btn.setObjectName("ActiveChip")
            btn.setCursor(Qt.PointingHandCursor)
            apply_soft_shadow(btn, self.dark_mode)
            btn.clicked.connect(lambda checked=False, tok=t: self._remove_token(tok))
            self.active_chips_layout.addWidget(btn)

    def _calc_total_query_hits(self, tokens: list) -> int:
        if not tokens:
            return 0
        w_docs = self.index_data.get("word_docs", {})
        if not w_docs:
            counts = [self._get_word_count(t) for t in tokens]
            return min(counts) if self._is_and_mode() else sum(counts)
        sets = [set(w_docs.get(t.lower(), []) or w_docs.get(t, [])) for t in tokens]
        if self._is_and_mode():
            res = sets[0]
            for s in sets[1:]:
                res = res & s
            return len(res)
        res = set()
        for s in sets:
            res = res | s
        return len(res)

    def _refresh_preview(self):
        q = self._build_query_string()
        self.query_preview_lbl.setText(q if q else "(確定ワードがここに表示されます)")
        if not hasattr(self, "total_hit_lbl"):
            return
        tokens = list(self.selected_tokens)
        raw = self.search_input.text().strip()
        if raw and not tokens:
            tokens.append(raw)
        if not tokens:
            self.total_hit_lbl.setText("")
            return
        total = self._calc_total_query_hits(tokens)
        tot_col = "#6EE7B7" if self.dark_mode else "#15803D"
        self.total_hit_lbl.setStyleSheet(f"font-weight: bold; color: {tot_col}; background: transparent;")
        self.total_hit_lbl.setText(f"計 {total:,} 件")

    def _resolve_sm_japanese_tokens(self, tokens: list):
        en_tokens = [t for t in tokens if t.isascii()]
        ja_tokens = [t for t in tokens if not t.isascii()]
        if len(ja_tokens) == 0:
            return en_tokens
        if len(ja_tokens) == 1:
            return en_tokens + ja_tokens
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Soundminer 日本語OR検索の選択")
        dlg.setIcon(QMessageBox.Question)
        dlg.setText("Soundminer の仕様上、OR検索に含められる日本語は1単語のみです。どちらを残しますか？")
        dlg.setInformativeText("※選択した日本語は、送信される検索クエリの最後尾に自動配置されます（画面のチップ並び順は変わりません）。")
        btns = {}
        for jt in ja_tokens:
            btns[dlg.addButton(f"「{jt}」を残す", QMessageBox.AcceptRole)] = jt
        btn_cancel = dlg.addButton("キャンセル", QMessageBox.RejectRole)
        exec_dialog(dlg)
        clicked = dlg.clickedButton()
        if clicked == btn_cancel or clicked not in btns:
            return None
        return en_tokens + [btns[clicked]]

    def _build_dispatch_query(self) -> str:
        tokens = list(self.selected_tokens)
        raw = self.search_input.text().strip()
        if raw and not tokens:
            tokens.append(raw)
        if not tokens:
            return ""
        logic = "AND" if self.target_daw == "PT" else self.daw_logic.get(self.target_daw, "OR")
        if self.target_daw == "SM":
            resolved = self._resolve_sm_japanese_tokens(tokens)
            if resolved is None:
                return ""
            tokens = resolved
            has_m, has_f = self.include_meta, False
            if has_m and not has_f:
                return ", ".join(tokens) if logic == "OR" else " ".join(tokens)
            elif not has_m and not has_f:
                items = [f"Filename:{t}" for t in tokens]
                return ", ".join(items) if logic == "OR" else " ".join(items)
            elif has_m and has_f:
                if logic == "OR":
                    return ", ".join(f"{t}, Pathname:{t}" for t in tokens)
                return " ".join(f"({t} OR Pathname:{t})" for t in tokens)
            else:
                if logic == "OR":
                    return ", ".join(f"Filename:{t}, Pathname:{t}" for t in tokens)
                return " ".join(f"(Filename:{t} OR Pathname:{t})" for t in tokens)
        if logic == "OR":
            return " OR ".join(tokens)
        return " ".join(tokens)

    def _prompt_accessibility_guide(self):
        app_bundle = next((p for p in Path(sys.executable).resolve().parents if p.suffix == ".app"), None)
        is_ext = bool(app_bundle and str(app_bundle).startswith("/Volumes/"))
        target_label = f"外付けドライブ（{app_bundle.parent}）の「Word Picks (Portable)」" if is_ext else "Mac本体（アプリケーションフォルダ）の「Word Picks」"
        list_name = "Word Picks (Portable)" if is_ext else "Word Picks"
        dlg = QMessageBox(self)
        dlg.setWindowTitle("自動送信のアクセス権限設定")
        dlg.setIcon(QMessageBox.Information)
        dlg.setText(
            f"{target_label}から自動送信を行うには、\n"
            "macOS の「アクセシビリティ」許可の再登録が必要です。"
        )
        dlg.setInformativeText(
            f"＜設定手順（アプリ更新時や別のSSDへ差し替えた場合も同様です）＞\n"
            f"1. 下のボタンから「アクセシビリティ」設定画面を開きます。\n"
            f"2. 一覧に既に「{list_name}」がある場合は、選択して下の\n"
            f"　「−」ボタンで一度削除してください（※スイッチの切替だけでは更新されません）。\n"
            f"3.「＋」ボタンを押し、同時に Finder で開かれた\n"
            f"　「Word Picks」を選択して追加（またはドラッグ＆ドロップ）してください。"
        )
        btn_open = dlg.addButton("アクセシビリティ設定とFinderを開く", QMessageBox.AcceptRole)
        dlg.addButton("閉じる", QMessageBox.RejectRole)
        exec_dialog(dlg)
        if dlg.clickedButton() == btn_open:
            subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])
            if app_bundle and app_bundle.exists():
                subprocess.Popen(["open", "-R", str(app_bundle)])

    def _dispatch_query(self, query_text: str):
        QApplication.clipboard().setText(query_text)
        if self.action_mode != "COPY" and sys.platform == "darwin":
            try:
                import ctypes, ctypes.util
                _ax_lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
                _ax_lib.AXIsProcessTrusted.restype = ctypes.c_bool
                if not _ax_lib.AXIsProcessTrusted():
                    self._flash_status("コピー完了（※アクセシビリティ権限の登録が必要です）")
                    self._prompt_accessibility_guide()
                    return
            except Exception:
                pass
        init_q = getattr(self, "_initial_manual_query", "")
        self.selected_tokens.clear()
        self.active_group_seed = init_q
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.blockSignals(False)
        self.focused_chip_idx = -1
        self._rebuild_active_chips()
        self._refresh_preview()
        if init_q:
            self._override_bg_query = init_q
            self._precomputed_async = None
            self._update_suggestions(init_q)
        if self.action_mode == "COPY":
            self._flash_status(f"コピー完了: {query_text}")
            return
        if sys.platform == "darwin":
            if self.is_pinned:
                _keep_geo = self.geometry()
                self.temp_unpinned = True
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowStaysOnTopHint)
                self.show()
                self.setGeometry(_keep_geo)
            keyword = DAW_DISPLAY_NAMES.get(self.target_daw, "Soundminer")
            self._flash_status(f"{keyword} へ送信中...")
            sc = f"""
            try
                tell application "System Events"
                    set targetProcs to (name of every process whose background only is false and name contains "{keyword}")
                    if (count of targetProcs) is 0 then return "NOT_RUNNING"
                    set appName to item 1 of targetProcs
                end tell
                tell application appName to activate
                delay 0.15
                tell application "System Events"
                    keystroke "f" using {{command down}}
                    delay 0.08
                    keystroke "v" using {{command down}}
                    delay 0.08
                    key code 36
                end tell
                return appName
            on error errMsg
                return "ERR:" & errMsg
            end try"""

            def _run_osa():
                res = subprocess.run(["osascript", "-e", sc], capture_output=True, text=True)
                out = res.stdout.strip()
                if out == "NOT_RUNNING":
                    msg = f"コピー完了（※{keyword} が起動していません）"
                elif out.startswith("ERR:") or res.returncode != 0:
                    msg = "コピー完了（※アクセシビリティ権限の再登録が必要です）"
                    QTimer.singleShot(0, self._prompt_accessibility_guide)
                else:
                    msg = f"{out} へ送信完了！"
                QTimer.singleShot(0, lambda m=msg: self._flash_status(m))

            threading.Thread(target=_run_osa, daemon=True).start()
        elif sys.platform == "win32":
            keyword = DAW_DISPLAY_NAMES.get(self.target_daw, "Soundminer")
            self._flash_status(f"{keyword} へ送信中...")
            def _run_win():
                ps_script = (
                    f"$ws = New-Object -ComObject WScript.Shell; "
                    f"$p = Get-Process | Where-Object {{ $_.MainWindowTitle -ne '' -and ($_.ProcessName -like '*{keyword}*' -or $_.MainWindowTitle -like '*{keyword}*') }} | Select-Object -First 1; "
                    f"if (-not $p) {{ Write-Output 'NOT_RUNNING'; exit 0 }}; "
                    f"if ($ws.AppActivate($p.Id)) {{ Start-Sleep -Milliseconds 150; $ws.SendKeys('^f'); Start-Sleep -Milliseconds 80; $ws.SendKeys('^v'); Start-Sleep -Milliseconds 80; $ws.SendKeys('{{ENTER}}'); Write-Output $p.ProcessName }} else {{ Write-Output 'ERR:ACTIVATE' }}"
                )
                res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True)
                out = res.stdout.strip()
                if out == "NOT_RUNNING":
                    msg = f"コピー完了 (※{keyword} が起動していません)"
                elif out.startswith("ERR:") or res.returncode != 0:
                    msg = f"コピー完了 (Ctrl+Vで貼付): {query_text}"
                else:
                    msg = f"{out} へ送信完了！"
                QTimer.singleShot(0, lambda m=msg: self._flash_status(m))
            threading.Thread(target=_run_win, daemon=True).start()
        else:
            self._flash_status(f"コピー完了 (Ctrl+Vで貼付): {query_text}")

    def _execute_primary_action(self):
        q = self._build_dispatch_query()
        if q:
            self._dispatch_query(q)

    def _status_font_px(self) -> int:
        return int(round(11 * max(0.75, min(2.0, getattr(self, "zoom_pct", 100) / 100.0))))

    def _flash_status(self, msg: str, timeout_ms: int = 3500):
        is_warn = any(k in msg for k in ("ヒットしません", "対象外です", "検索されません"))
        col = ("#FDA4AF" if self.dark_mode else "#BE123C") if is_warn else ACCENT_BLUE
        self.status_lbl.setStyleSheet(f"font-size: {self._status_font_px()}px; color: {col}; font-weight: bold;")
        self.status_lbl.setText(msg)
        if hasattr(self, "_status_timer"):
            self._status_timer.stop()
            if msg and msg != "Ready" and not msg.endswith("..."):
                self._status_timer.start(timeout_ms)

    def _clear_all(self):
        self.selected_tokens.clear()
        self.active_group_seed = ""
        self._last_search_snapshot = None
        self._initial_search_snapshot = None
        self.search_input.clear()
        self.focused_chip_idx = -1
        self._rebuild_active_chips()
        self._refresh_preview()
        self._update_suggestions("")
        self._flash_status("Ready")
        self.search_input.setFocus()

    def _restore_window_state(self):
        geom = self.settings.value("geometry")
        if geom:
            self.restoreGeometry(geom)
        else:
            self.resize(410, 460)

    def closeEvent(self, event):
        try:
            self.hide()
            QApplication.processEvents()
        except Exception:
            pass
        try:
            import sync_manager as _sm
            _sm.sync_all_connected_ssds(STORAGE_DIR)
        except Exception:
            pass
        self.settings.setValue("geometry", self.saveGeometry())
        super().closeEvent(event)

    def _on_pred_chk(self, state):
        self.enable_predict = bool(state)
        self.settings.setValue("enable_predict", self.enable_predict)
        # removed dead hook: self._refresh_inline_hints(self.search_input.text())

    def _on_spell_chk(self, state):
        self.enable_spellcheck = bool(state)
        self.settings.setValue("enable_spellcheck", self.enable_spellcheck)
        # removed dead hook: self._refresh_inline_hints(self.search_input.text())

    def _set_zoom(self, pct: int):
        self.zoom_pct = max(75, min(200, pct))
        self.settings.setValue("zoom_pct", self.zoom_pct)
        self._apply_theme_and_styles()
        self._flash_status(f"表示倍率: {self.zoom_pct}%")

    def _change_zoom(self, delta: int):
        self._set_zoom(self.zoom_pct + delta)

    def _show_zoom_menu(self):
        menu = QMenu(self)
        ctrl_act = QWidgetAction(menu)
        box = QWidget()
        hl = QHBoxLayout(box)
        hl.setContentsMargins(8, 6, 8, 6)
        hl.setSpacing(6)
        b_minus = QPushButton("－")
        b_minus.setFixedWidth(30)
        lbl_z = QLabel(f"{self.zoom_pct}%")
        lbl_z.setAlignment(Qt.AlignCenter)
        lbl_z.setStyleSheet("font-weight: bold; min-width: 44px;")
        b_plus = QPushButton("＋")
        b_plus.setFixedWidth(30)
        b_minus.clicked.connect(lambda: (self._change_zoom(-5), lbl_z.setText(f"{self.zoom_pct}%")))
        b_plus.clicked.connect(lambda: (self._change_zoom(5), lbl_z.setText(f"{self.zoom_pct}%")))
        hl.addWidget(b_minus)
        hl.addWidget(lbl_z)
        hl.addWidget(b_plus)
        ctrl_act.setDefaultWidget(box)
        menu.addAction(ctrl_act)
        menu.addSeparator()
        for p_val in (75, 85, 100, 115, 125, 140, 150, 175, 200):
            act = menu.addAction(f"{'✓ ' if self.zoom_pct == p_val else '    '}{p_val}%{'（標準）' if p_val == 100 else ''}")
            act.triggered.connect(lambda checked=False, v=p_val: self._set_zoom(v))
        menu.exec(self.zoom_btn.mapToGlobal(QPoint(0, self.zoom_btn.height())))

    # ------------------------------------------
    # インライン予測変換 ＆ スペル補正エンジン
    # ------------------------------------------





    def _accept_prediction_or_spell(self, only_spell: bool = False) -> bool:
        suf, cor = getattr(self.search_input, "ghost_suffix", ""), getattr(self.search_input, "correction_hint", "")
        pre, base_txt = getattr(self.search_input, "preedit_str", ""), self.search_input.text()
        full_txt = base_txt + pre
        if pre:
            self.search_input.preedit_str = ""
            QApplication.inputMethod().reset()
        self.search_input.set_hints("", "")
        if not only_spell and suf:
            self.search_input.setText(full_txt + suf)
            self.search_input.setCursorPosition(len(self.search_input.text()))
            return True
        if cor:
            if pre and base_txt and not base_txt.endswith((" ", "　")):
                self.search_input.setText(f"{base_txt}{cor}")
            else:
                parts = full_txt.replace("　", " ").split(" ")
                parts[-1] = cor
                self.search_input.setText(" ".join(parts))
            self.search_input.setCursorPosition(len(self.search_input.text()))
            return True
        return False

    # ------------------------------------------
    # 音声入力制御（ON/OFF・効果音・自動英訳変換）
    # ------------------------------------------
    def _show_mic_timeout_menu(self, pos):
        menu = QMenu(self)
        act = QWidgetAction(menu)
        box = QWidget()
        vl = QVBoxLayout(box)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(6)
        title = QLabel("自動終了")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 10px; font-weight: bold;")
        vl.addWidget(title)
        val_lbl = QLabel(f"{self.voice_timeout:.1f}秒")
        val_lbl.setAlignment(Qt.AlignCenter)
        val_lbl.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {ACCENT_BLUE};")
        vl.addWidget(val_lbl)
        v_slider = QSlider(Qt.Vertical)
        v_slider.setRange(2, 20)
        v_slider.setSingleStep(1)
        v_slider.setPageStep(1)
        v_slider.setTickPosition(QSlider.TicksRight)
        v_slider.setTickInterval(2)
        v_slider.setFixedHeight(110)
        v_slider.setValue(int(round(self.voice_timeout * 2)))

        def on_v_change(v: int):
            sec = v * 0.5
            self.voice_timeout = sec
            self.settings.setValue("voice_timeout", sec)
            val_lbl.setText(f"{sec:.1f}秒")
            self._flash_status(f"音声タイムアウト: {sec:.1f}秒")

        v_slider.valueChanged.connect(on_v_change)
        s_wrap = QHBoxLayout()
        s_wrap.addStretch()
        s_wrap.addWidget(v_slider)
        s_wrap.addStretch()
        vl.addLayout(s_wrap)
        rst_b = QPushButton("3.0秒")
        rst_b.setObjectName("SubBtn")
        rst_b.setStyleSheet("padding: 2px 6px; font-size: 10px;")
        rst_b.clicked.connect(lambda: v_slider.setValue(6))
        vl.addWidget(rst_b)
        act.setDefaultWidget(box)
        menu.addAction(act)
        menu.exec(self.mic_btn.mapToGlobal(QPoint(0, self.mic_btn.height())))

    def _open_shortcut_dialog(self):
        dlg = ShortcutDialog(self, self.voice_shortcut, self.send_shortcut)
        if dlg.exec() == QDialog.Accepted:
            self.voice_shortcut = dlg.voice_edit.text().strip() or "Ctrl ×2"
            self.send_shortcut = dlg.send_edit.text().strip() or "Return"
            self.voice_timeout = float(dlg.timeout_spin.value())
            self.settings.setValue("voice_shortcut", self.voice_shortcut)
            self.settings.setValue("send_shortcut", self.send_shortcut)
            self.settings.setValue("voice_timeout", self.voice_timeout)
            self.mic_btn.setToolTip(f"左クリック: 音声入力 ON/OFF（{self.voice_shortcut}）\n右クリック: タイムアウト秒数（縦スライダー）")
            self._apply_theme_and_styles()
            self._flash_status(f"ショートカット更新: 音声[{self.voice_shortcut}] / 送信[{self.send_shortcut}]")

    def _force_mic_timeout(self, sid: int):
        if getattr(self, "_mic_session_id", 0) == sid and self.is_recording:
            self._toggle_voice_input()

    def _play_mic_cue(self, is_start: bool):
        if sys.platform != "darwin":
            return
        vol_lvl = max(0, min(10, int(getattr(self, "mic_cue_volume", 4))))
        if vol_lvl == 0:
            return
        af_vol = f"{vol_lvl * 0.085:.2f}"
        caf_path = f"{MAC_SYS_SOUND_DIR}/{'begin_record.caf' if is_start else 'end_record.caf'}"
        fb_path = f"{MAC_FALLBACK_SOUND_DIR}/{'Ping.aiff' if is_start else 'Bottle.aiff'}"
        snd = caf_path if Path(caf_path).exists() else fb_path
        if Path(snd).exists():
            try:
                subprocess.Popen(["afplay", "-v", af_vol, snd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass

    def _toggle_voice_input(self):
        if self.is_recording and self.voice_worker is not None:
            self._play_mic_cue(False)
            self.voice_worker.stop_recording()
            self.is_recording = False
            self._apply_theme_and_styles()
            return
        if self.voice_worker is not None and self.voice_worker.isRunning():
            self._flash_status("前の音声処理を完了中です。少しお待ちください...")
            return
        self._play_mic_cue(True)
        self.is_recording = True
        self._apply_theme_and_styles()
        self._mic_session_id = getattr(self, "_mic_session_id", 0) + 1
        sid = self._mic_session_id
        QTimer.singleShot(MIC_FORCE_TIMEOUT_MS, lambda: self._force_mic_timeout(sid))
        self.voice_worker = VoiceWorker(STORAGE_DIR / "models", silence_timeout=self.voice_timeout)
        self.voice_worker.partial_ready.connect(self._on_voice_partial)
        self.voice_worker.finished_ready.connect(self._on_voice_transcribed)
        self.voice_worker.error_occurred.connect(self._on_voice_error)
        self.voice_worker.start()

    def _is_mac_english_input(self) -> bool:
        if sys.platform != "darwin":
            return True
        try:
            out = subprocess.run(["defaults", "read", "com.apple.HIToolbox", "AppleSelectedInputSources"], capture_output=True, text=True, timeout=0.3).stdout
            if "com.apple.inputmethod.Kotoeri" in out or "com.google.inputmethod.Japanese" in out:
                return "Roman" in out and "Japanese" not in out.split("KeyboardLayout Name")[-1]
            return True
        except Exception:
            return True

    def _split_compound_katakana(self, word: str) -> list:
        if word.isascii() or len(word) < 4 or not all('ァ' <= ch <= 'ン' or ch == 'ー' for ch in word):
            return [word]
        for kk in sorted([k for k in self.ja_to_en.keys() if not k.isascii() and len(k) >= 2], key=len, reverse=True):
            if word.startswith(kk) and len(word) > len(kk) + 1:
                return [kk] + self._split_compound_katakana(word[len(kk):])
        return [word]

    def _resolve_accurate_english(self, word: str) -> str:
        vocab = self._get_vocab_pool()
        en_vocab = {k: v for k, v in vocab.items() if k.isascii() and len(k) >= 3 and v >= 3}
        is_en_mode = self._is_mac_english_input()
        if word.isascii():
            low = word.lower()
            if not is_en_mode:
                katas = [j for j in self.en_to_ja.get(low, []) if all('ァ' <= c <= 'ン' or c == 'ー' for c in j)]
                if katas:
                    return katas[0]
            if en_vocab.get(low, 0) >= 10:
                return low
            best_w, best_s = low, 0.0
            for ew, cnt in en_vocab.items():
                if abs(len(ew) - len(low)) > 2:
                    continue
                sim = SequenceMatcher(None, low, ew).ratio()
                if sim >= 0.78 and (sim + min(0.18, (cnt ** 0.25) * 0.03)) > best_s:
                    best_s, best_w = sim + min(0.18, (cnt ** 0.25) * 0.03), ew
            return best_w
        if not all('ァ' <= ch <= 'ン' or ch == 'ー' for ch in word) or not is_en_mode:
            return word
        dict_cands = [e.lower() for e in self.ja_to_en.get(to_katakana(word).lower(), [])]
        if dict_cands:
            dict_cands.sort(key=lambda x: self._get_word_count(x), reverse=True)
            return dict_cands[0]
        variants, sk_map, cand_pool = kana_to_romaji_variants(word), self.index_data.get("skeleton_map", {}), set()
        for rv in variants:
            if rv in en_vocab:
                cand_pool.add(rv)
            sk = consonant_skeleton(rv)
            if len(sk) >= 2 and sk in sk_map:
                cand_pool.update(w for w in sk_map[sk] if w in en_vocab)
        if len(cand_pool) < 5:
            top_ens = [w for w, _ in sorted(en_vocab.items(), key=lambda x: x[1], reverse=True)[:8000]]
            for rv in variants:
                for ew in top_ens:
                    if abs(len(ew) - len(rv)) <= 2 and ew[0] == rv[0]:
                        cand_pool.add(ew)
        best_en, best_score = "", 0.0
        for ew in cand_pool:
            cnt = en_vocab.get(ew, 1)
            score = max(SequenceMatcher(None, rv, ew).ratio() for rv in variants) + (0.16 if any(consonant_skeleton(rv) == consonant_skeleton(ew) for rv in variants) else 0.0) + min(0.22, (cnt ** 0.25) * 0.035)
            if score > best_score:
                best_score, best_en = score, ew
        return best_en if (best_en and best_score >= 0.82) else word

    def _convert_voice_to_english(self, text: str) -> str:
        split_words = []
        for w in [w for w in text.replace("　", " ").split(" ") if w]:
            split_words.extend(self._split_compound_katakana(w))
        return " ".join(self._resolve_accurate_english(w) for w in split_words)

    def _on_voice_partial(self, text: str):
        conv = self._convert_voice_to_english(text)
        self.search_input.setText(conv)
        self.search_input.setCursorPosition(len(conv))

    def _on_voice_transcribed(self, text: str):
        if self.is_recording:
            self._play_mic_cue(False)
        self.is_recording = False
        self._apply_theme_and_styles()
        conv = self._convert_voice_to_english(text)
        self.search_input.setFocus()
        self.search_input.setText(conv)
        self.search_input.setCursorPosition(len(conv))
        self._flash_status(f"音声入力完了: {conv}")

    def _on_voice_error(self, err_msg: str):
        if self.is_recording:
            self._play_mic_cue(False)
        self.is_recording = False
        self._apply_theme_and_styles()
        self._flash_status(err_msg)

    def _create_new_db(self):
        from qt_compat import QInputDialog
        import time as _t_db
        val, ok = QInputDialog.getText(
            self,
            "新しいデータベースを作成",
            "データベース名を入力してください（例: 会社用SFX / 個人用）:",
        )
        if not ok or not val.strip():
            return
        new_id = f"db_{int(_t_db.time())}"
        new_name = val.strip()
        new_p = DB_DIR / f"{new_id}.json"
        IndexBuilder().export_index(new_p)
        try:
            d = json.loads(new_p.read_text(encoding="utf-8"))
            d["_db_meta"] = {"id": new_id, "name": new_name}
            new_p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        self.settings.setValue("active_db_id", new_id)
        for ca in ("_cache__find_candidates", "_cache__get_cooccurrence_items", "_sorted_local_vocab", "_full_vocab_bigram_idx"):
            v = getattr(self, ca, None)
            if isinstance(v, dict): v.clear()
            else: setattr(self, ca, None)
        self._load_all_data()
        self._refresh_db_combo()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._flash_status(f"新しいデータベース「{new_name}」を作成し切り替えました")

    def _rename_current_db(self):
        from qt_compat import QInputDialog
        active_p = self._get_active_db_path()
        cur_name = "メインライブラリ"
        try:
            d = json.loads(active_p.read_text(encoding="utf-8"))
            cur_name = (d.get("_db_meta") or {}).get("name") or cur_name
        except Exception:
            d = {}
        val, ok = QInputDialog.getText(self, "データベース名の変更", "新しいデータベース名:", text=cur_name)
        if ok and val.strip():
            d["_db_meta"] = {"id": active_p.stem, "name": val.strip()}
            active_p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            self._update_db_catalog_entry(active_p, d)
            self._refresh_db_combo()
            self._flash_status(f"データベース名を「{val.strip()}」に変更しました")

    def _delete_current_db(self):
        dbs = self._list_databases()
        if len(dbs) <= 1:
            QMessageBox.information(self, "削除不可", "最後の1つのデータベースは削除できません。")
            return
        active_p = self._get_active_db_path()
        if QMessageBox.question(self, "データベース削除", f"現在選択中のデータベース（{self.db_combo.currentText()}）を削除しますか？") == QMessageBox.Yes:
            active_p.unlink(missing_ok=True)
            self.settings.setValue("active_db_id", self._list_databases()[0][0])
            self._load_all_data()
            self._refresh_db_combo()
            self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
            self._flash_status("データベースを削除しました")


    def _toggle_hint_setting(self, key: str, checked: bool):
        self.settings.setValue(key, bool(checked))
        self.settings.sync()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._refresh_drawer_lists()

    def _manual_learn_dialog(self):
        dlg = LinkWordDialog(self, seed_text=self.search_input.text().strip())
        if dlg.exec() == QDialog.Accepted:
            w1, w2 = dlg.inp_left.text().strip(), dlg.inp_right.text().strip()
            if w1 and w2:
                for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
                    lst = d_obj.setdefault("ja_to_en", {}).setdefault(w1, [])
                    if w2 not in lst:
                        lst.append(w2)
                    f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                self._rebuild_lookup_tables()
                self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
                self._flash_status(f"紐付け完了: {w1} ⇔ {w2}")

    def _toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.temp_unpinned = False
        self.settings.setValue("is_pinned", self.is_pinned)
        self._apply_pin_state()

    def _apply_pin_state(self):
        z_scale = max(0.75, min(2.00, getattr(self, "zoom_pct", 100) / 100.0))
        hdr_sz = int(round(28 * z_scale))
        hdr_r = int(round(7 * z_scale))
        ic_sz = int(round(19 * z_scale))
        flags = self.windowFlags()
        has_top = bool(flags & Qt.WindowStaysOnTopHint)
        if bool(self.is_pinned and not self.temp_unpinned) == has_top:
            return
        active_pin = self.is_pinned and not self.temp_unpinned
        self.pin_btn.setFixedSize(hdr_sz, hdr_sz)
        self.pin_btn.setIconSize(QSize(ic_sz, ic_sz))
        if active_pin:
            self.setWindowFlags(flags | Qt.WindowStaysOnTopHint)
            self.pin_btn.setStyleSheet(f"background-color: {ACCENT_BLUE}; border: none; border-radius: {hdr_r}px; padding: 0px;")
        else:
            self.setWindowFlags(flags & ~Qt.WindowStaysOnTopHint)
            btn_bg = "#444A57" if self.dark_mode else "#E2E5EB"
            self.pin_btn.setStyleSheet(f"background-color: {btn_bg}; border: none; border-radius: {hdr_r}px; padding: 0px;")
        apply_soft_shadow(self.pin_btn, self.dark_mode)
        self.pin_btn.setIcon(make_vector_icon("pin", "#FFFFFF" if active_pin else ("#F8FAFC" if self.dark_mode else "#334155")))
        self.show()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._apply_theme_and_styles(drag_hover=True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._apply_theme_and_styles(drag_hover=False)

    def dropEvent(self, event):
        self._apply_theme_and_styles(drag_hover=False)
        urls = event.mimeData().urls()
        if urls:
            self._start_indexing(urls[0].toLocalFile())

    def _prompt_import_target_db(self, source_name: str):
        from qt_compat import QDialog, QVBoxLayout, QRadioButton, QLineEdit, QDialogButtonBox, QLabel
        active_p = self._get_active_db_path()
        cur_name = "メインライブラリ"
        try:
            meta = json.loads(active_p.read_text(encoding="utf-8")).get("_db_meta") or {}
            if meta.get("name"):
                cur_name = meta["name"]
        except Exception:
            pass
        dlg = QDialog(self)
        dlg.setWindowTitle("取り込み先データベースの選択")
        dlg.setMinimumWidth(360)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f"取り込み元: {source_name}"))
        rb_merge = QRadioButton(f"現在のデータベース（{cur_name}）に統合する")
        rb_new = QRadioButton("新しいデータベースを作成して取り込む")
        rb_merge.setChecked(True)
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("新しいデータベース名（例: 会社用SFX / 個人用）")
        name_edit.setEnabled(False)
        rb_new.toggled.connect(name_edit.setEnabled)
        lay.addWidget(rb_merge)
        lay.addWidget(rb_new)
        lay.addWidget(name_edit)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.Accepted:
            return None
        if rb_new.isChecked():
            import time as _t_db
            new_id = f"db_{int(_t_db.time())}"
            new_name = name_edit.text().strip() or f"ライブラリ_{int(_t_db.time()) % 10000}"
            new_p = DB_DIR / f"{new_id}.json"
            self.settings.setValue("active_db_id", new_id)
            return (new_p, new_name, True)
        return (active_p, cur_name, False)

    def _start_indexing(self, path_str: str):
        p = Path(path_str)
        if not p.exists():
            return
        choice = self._prompt_import_target_db(p.name)
        if choice is None:
            return
        target_db_path, db_name, create_new = choice
        if hasattr(self, "db_combo"):
            self.db_combo.setEnabled(False)
        self.worker = IndexWorker(
            path_str,
            include_wav_meta=True,
            target_db_path=target_db_path,
            db_name=db_name,
            create_new=create_new,
        )
        self.worker.progress.connect(self._flash_status)
        self.worker.finished_ok.connect(self._on_indexing_done)
        self.worker.start()

    def _on_indexing_done(self, msg: str):
        if hasattr(self, "db_combo"):
            self.db_combo.setEnabled(True)
        for ca in ("_cache__find_candidates", "_cache__get_cooccurrence_items", "_sorted_local_vocab", "_full_vocab_bigram_idx"):
            v = getattr(self, ca, None)
            if isinstance(v, dict):
                v.clear()
            else:
                setattr(self, ca, None)
        self._load_all_data()
        self.__dict__.setdefault("_db_memory_cache", {}).clear()
        self._update_db_catalog_entry(self._get_active_db_path(), self.index_data)
        self._refresh_db_combo()
        self._refresh_drawer_lists()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._flash_status(msg)

    def _prompt_initial_ssd_import(self):
        try:
            if STORAGE_DIR.name != "launcher_data":
                return
            import sync_manager as _sm
            from qt_compat import QCheckBox
            if self.user_dict.get("skip_portable_setup_guide"):
                return

            def _dir_has_real_db(db_dir: Path) -> bool:
                if not db_dir.exists():
                    return False
                for f in db_dir.iterdir():
                    if f.name == "_catalog.json":
                        continue
                    if f.suffix in (".json", ".pkl") and f.is_file() and f.stat().st_size > 10240:
                        return True
                return False

            if _dir_has_real_db(DB_DIR):
                return

            has_host_db = _dir_has_real_db(_sm.HOST_STORAGE_DIR / "databases")

            box = QMessageBox(self)
            box.setWindowTitle("外付けドライブ 初回セットアップ")
            box.setIcon(QMessageBox.Information)
            cb = QCheckBox("次回からこの案内を自動で表示しない")
            box.setCheckBox(cb)

            if has_host_db:
                box.setText("外付けドライブ上の Word Picks を認識しました。\nMac本体のデータベースと同期しますか？")
                box.setInformativeText(
                    "・「Mac本体と同期する」：本体と学習辞書・DBを共有し、今後も自動で双方向同期します。\n"
                    "・「データベースをインポート...」：Mac本体とは自動同期せず、このドライブ専用の独立ライブラリ（別プロジェクト）として扱います。"
                )
                btn_sync = box.addButton("Mac本体と同期する", QMessageBox.ActionRole)
                btn_import = box.addButton("データベースをインポート...", QMessageBox.ActionRole)
                btn_later = box.addButton("あとで設定する", QMessageBox.ActionRole)
                box.setDefaultButton(btn_sync)
            else:
                box.setText("外付けドライブ上の Word Picks を認識しました。\n効果音データベースがまだ登録されていません。")
                box.setInformativeText("効果音リスト（TSV / CSV / フォルダ）をインポートすると、別のMacに繋ぎ替えてもすぐに検索できるようになります。")
                btn_sync = None
                btn_import = box.addButton("今すぐデータベースをインポート...", QMessageBox.AcceptRole)
                btn_later = box.addButton("あとで設定する", QMessageBox.RejectRole)
                box.setDefaultButton(btn_import)

            box.exec()
            if cb.isChecked():
                self.user_dict["skip_portable_setup_guide"] = True
                self._save_user_dict()

            clicked = box.clickedButton()
            if btn_sync is not None and clicked == btn_sync:
                ok, sync_msg = _sm.sync_pair_dirs(_sm.HOST_STORAGE_DIR, STORAGE_DIR, force=True)
                self._load_all_data()
                if hasattr(self, "db_combo") and self.db_combo.count() > 0:
                    for _i in range(self.db_combo.count()):
                        _t = self.db_combo.itemText(_i)
                        if "(" in _t:
                            self.db_combo.setCurrentIndex(_i)
                            break
                if hasattr(self, "_refresh_suggestions"):
                    self._refresh_suggestions()
                QMessageBox.information(self, "同期完了", f"Mac本体のデータベースと同期しました。\n\n{sync_msg}")
            elif clicked == btn_import:
                if has_host_db:
                    QMessageBox.information(
                        self,
                        "独立ライブラリとしてセットアップ",
                        "この外付けドライブは Mac本体とは自動同期せず、独立した別プロジェクト用ライブラリとして扱われます。\n\n"
                        "続けて設定メニューから効果音データベースをインポートしてください。\n"
                        "（※後から歯車メニューの「今すぐ外付けSSDと双方向同期を実行」で手動統合することも可能です）"
                    )
                self._show_settings_menu()
        except Exception:
            pass


    def _export_to_external_ssd_ui(self):
        import sync_manager as _sm
        target = QFileDialog.getExistingDirectory(self, "引き継ぎ先の外付けSSDフォルダを選択", "/Volumes")
        if not target:
            return
        try:
            app_b = Path(sys.executable).resolve().parents[2] if getattr(sys, "frozen", False) else (Path(__file__).resolve().parent / "dist/Word Picks.app")
            summary = _sm.export_to_external_ssd(Path(target), STORAGE_DIR, app_b if app_b.exists() else None)
            self._flash_status("外付けSSDへのデータ引き継ぎが完了しました！")
            QMessageBox.information(self, "外付けSSD 引き継ぎ完了", f"外付けSSDへの引き継ぎと同期ペアリングが完了しました。\n\n{summary}")
        except Exception as e:
            QMessageBox.warning(self, "引き継ぎエラー", f"外付けSSDへの引き継ぎ中にエラーが発生しました:\n{e}")

    def _sync_external_ssds_now(self):
        self._run_bg_ssd_sync(notify_empty=True)


    def _show_settings_menu(self):
        menu = QMenu(self)
        title_act = QWidgetAction(menu)
        title_lbl = QLabel("── 辞書構築（画面内のどこかにドラッグ＆ドロップでも可能） ──")
        t_col = "#CBD5E1" if self.dark_mode else "#5C6470"
        title_lbl.setStyleSheet(f"padding: 6px 12px; font-size: 11px; color: {t_col}; background: transparent;")
        title_act.setDefaultWidget(title_lbl)
        menu.addAction(title_act)
        a_tsv = menu.addAction("Soundminerの書き出しテキストを元に辞書を生成...")
        a_dir = menu.addAction("効果音フォルダを元に辞書を生成...")
        menu.addSeparator()
        a_ssd_exp = menu.addAction("外付けSSDへデータ一式を引き継ぎ（コピー）...")
        a_ssd_exp.triggered.connect(self._export_to_external_ssd_ui)
        a_ssd_sync = menu.addAction("今すぐ外付けSSDと双方向同期を実行")
        a_ssd_sync.triggered.connect(self._sync_external_ssds_now)
        menu.addSeparator()
        a_gh_dict = menu.addAction("公式マスター辞書をオンラインで最新に更新...")
        a_gh_dict.triggered.connect(self._update_dict_from_github)
        a_gh_app = menu.addAction("アプリのアップデートを確認...")
        a_gh_app.triggered.connect(lambda _=False: self._check_github_updates(silent=False))
        a_gh_repo = menu.addAction("【開発者用】オンライン更新の接続先設定...") if DEV_REPO_DIR.exists() else None
        if a_gh_repo is not None:
            a_gh_repo.triggered.connect(self._configure_github_repo)
        a_gh_push = menu.addAction("【開発者用】公式マスター辞書をオンライン公開...") if DEV_REPO_DIR.exists() else None
        if a_gh_push is not None:
            a_gh_push.triggered.connect(self._publish_dict_to_github)
        a_imp = None
        a_exp = menu.addAction("ローカルで育てた辞書をファイルに書き出す...")
        menu.addSeparator()
        a_sc = menu.addAction("音声・ショートカット設定...")
        menu.addSeparator()
        a_db_new = menu.addAction("新しいデータベースを作成...")
        a_db_ren = menu.addAction("現在のデータベース名を変更...")
        a_db_del = menu.addAction("現在のデータベースを削除...")
        a_rst = menu.addAction("ライブラリの件数データを空にする（再構築用）")

        act = menu.addSeparator()
        act = act_cand_hint = menu.addAction("候補・紐付けチップに [翻訳] を表示")
        act = act_cand_hint.setCheckable(True)
        act = act_cand_hint.setChecked(self.settings.value("show_candidate_hint", True, type=bool))
        act = act_cand_hint.toggled.connect(lambda c: self._toggle_hint_setting("show_candidate_hint", c))

        act = act_rel_hint = menu.addAction("関連語チップに [翻訳] を表示")
        act = act_rel_hint.setCheckable(True)
        act = act_rel_hint.setChecked(self.settings.value("show_related_hint", True, type=bool))
        act = act_rel_hint.toggled.connect(lambda c: self._toggle_hint_setting("show_related_hint", c))
        act = act_fav_hint = menu.addAction("お気に入りチップに [翻訳] を表示")
        act = act_fav_hint.setCheckable(True)
        act = act_fav_hint.setChecked(self.settings.value("show_fav_hint", True, type=bool))
        act = act_fav_hint.toggled.connect(lambda c: self._toggle_hint_setting("show_fav_hint", c))

        act = act_rank_hint = menu.addAction("検索履歴・検索頻度チップに [翻訳] を表示")
        act = act_rank_hint.setCheckable(True)
        act = act_rank_hint.setChecked(self.settings.value("show_rank_hint", True, type=bool))
        act = act_rank_hint.toggled.connect(lambda c: self._toggle_hint_setting("show_rank_hint", c))

        act = menu.exec(self.menu_btn.mapToGlobal(QPoint(0, self.menu_btn.height())))
        if act == a_tsv:
            fp, _ = QFileDialog.getOpenFileName(self, "Soundminerの書き出しテキストを選択", "", "Text Files (*.txt *.tsv)")
            if fp:
                self._start_indexing(fp)
        elif act == a_dir:
            dp = QFileDialog.getExistingDirectory(self, "効果音フォルダを選択")
            if dp:
                self._start_indexing(dp)
        elif a_imp is not None and act == a_imp:
            fp, _ = QFileDialog.getOpenFileName(self, "公式マスター辞書ファイルを選択", "", "JSON Files (*.json)")
            if fp:
                BASE_DICT_FILE.write_text(Path(fp).read_text(encoding="utf-8"), encoding="utf-8")
                self._load_all_data()
                self._flash_status("公式マスター辞書を最新にアップデートしました！")
        elif act == a_exp:
            fp, _ = QFileDialog.getSaveFileName(self, "ローカルで育てた辞書を保存", "soundpick_local_dict.json", "JSON Files (*.json)")
            if fp:
                Path(fp).write_text(json.dumps({"ja_to_en": dict(self.ja_to_en)}, ensure_ascii=False, indent=2), encoding="utf-8")
                self._flash_status("ローカルで育てた辞書を書き出しました！")
        elif act == a_sc:
            self._open_shortcut_dialog()
        elif act == a_db_new:
            self._create_new_db()
        elif act == a_db_ren:
            self._rename_current_db()
        elif act == a_db_del:
            self._delete_current_db()
        elif act == a_rst:
            if QMessageBox.question(self, "確認", "現在選択中のデータベースの件数データを空にしますか？\n（ローカルで育てた日英・ローマ字辞書は消えません）") == QMessageBox.Yes:
                IndexBuilder().export_index(self._get_active_db_path())
                self._load_all_data()
                self._update_suggestions("")
                self._flash_status("ライブラリの件数データを空にしました")

    def _get_github_repo(self) -> str:
        repo = (self.settings.value("github_repo", DEFAULT_GITHUB_REPO, type=str) or DEFAULT_GITHUB_REPO).strip()
        return repo.strip("/")


    def _configure_github_repo(self):
        from qt_compat import QInputDialog
        cur = self._get_github_repo()
        val, ok = QInputDialog.getText(self, "GitHub リポジトリ設定", "GitHub リポジトリ名（OWNER/REPO 形式）:", text=cur)
        if ok and "/" in val.strip():
            self.settings.setValue("github_repo", val.strip().strip("/"))
            self._flash_status(f"GitHubリポジトリを {val.strip()} に設定しました")


    def _update_dict_from_github(self):
        import urllib.request, time as _t_gh
        repo = self._get_github_repo()
        url = f"https://raw.githubusercontent.com/{repo}/main/base_dict.json"
        self._flash_status("GitHubから公式マスター辞書を取得中...")
        bridge = _SimpleBridge(self)
        self._gh_dict_bridge = bridge

        def _on_done(payload):
            ok, msg, raw_text = payload
            if not ok:
                QMessageBox.warning(self, "オンライン更新エラー", f"辞書の取得に失敗しました:\n{msg}\n\nURL: {url}")
                self._flash_status("オンライン辞書更新に失敗しました")
                return
            try:
                bkp_dir = STORAGE_DIR / "backups"
                bkp_dir.mkdir(parents=True, exist_ok=True)
                if BASE_DICT_FILE.exists():
                    (bkp_dir / f"base_dict_{int(_t_gh.time())}.json").write_text(BASE_DICT_FILE.read_text(encoding="utf-8"), encoding="utf-8")
                BASE_DICT_FILE.write_text(raw_text, encoding="utf-8")
                if DEV_REPO_DIR.exists():
                    (DEV_REPO_DIR / "base_dict.json").write_text(raw_text, encoding="utf-8")
                self._load_all_data()
                self._ensure_unified_dict(force=True)
                self.__dict__.setdefault("_cache__find_candidates", {}).clear()
                self.__dict__.setdefault("_cache__get_cooccurrence_items", {}).clear()
                self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
                self._flash_status(f"公式マスター辞書を最新に更新しました ({msg})")
                QMessageBox.information(self, "更新完了", f"公式マスター辞書を最新に更新しました。\n{msg}")
            except Exception as exc:
                QMessageBox.warning(self, "保存エラー", f"辞書の適用中にエラーが発生しました:\n{exc}")

        bridge.ready.connect(_on_done)

        def _worker():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "WordPicks-Updater/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    raw = resp.read().decode("utf-8")
                parsed = json.loads(raw)
                if not isinstance(parsed, dict) or ("ja_to_en" not in parsed and "en_synonyms" not in parsed):
                    raise ValueError("有効な辞書JSON（ja_to_en / en_synonyms）ではありません")
                ver = parsed.get("version", "latest")
                cnt = len(parsed.get("ja_to_en", {}))
                bridge.ready.emit((True, f"v{ver} / {cnt:,}語", raw))
            except Exception as e:
                bridge.ready.emit((False, str(e), ""))

        threading.Thread(target=_worker, daemon=True).start()


    def _publish_dict_to_github(self):
        from qt_compat import QInputDialog
        import subprocess, datetime
        if not DEV_REPO_DIR.exists():
            QMessageBox.warning(self, "開発フォルダ未検出", f"開発フォルダが見つかりません:\n{DEV_REPO_DIR}")
            return
        src_p = BASE_DICT_FILE if BASE_DICT_FILE.exists() else (DEV_REPO_DIR / "base_dict.json")
        try:
            data = json.loads(src_p.read_text(encoding="utf-8"))
        except Exception as e:
            QMessageBox.warning(self, "JSON構文エラー", f"辞書のJSONが破損しているため公開を中止しました:\n{e}")
            return
        ver, ok = QInputDialog.getText(self, "GitHubへ公式マスター辞書を公開（Push）", f"収録語彙数: {len(data.get('ja_to_en', {})):,}語\nバージョン番号:", text=datetime.datetime.now().strftime("%Y.%m.%d.%H%M"))
        if not ok or not ver.strip(): return
        data["version"] = ver.strip()
        serialized = json.dumps(data, ensure_ascii=False, indent=2)
        (DEV_REPO_DIR / "base_dict.json").write_text(serialized, encoding="utf-8")
        BASE_DICT_FILE.write_text(serialized, encoding="utf-8")
        self._flash_status("GitHubへ公式マスター辞書を公開（Push）中...")
        bridge = _SimpleBridge(self)
        self._gh_push_bridge = bridge
        bridge.ready.connect(lambda r: (self._flash_status(f"GitHubへ辞書 v{ver.strip()} を公開しました！"), QMessageBox.information(self, "公開完了", r[1])) if r[0] else (self._flash_status("公開失敗"), QMessageBox.warning(self, "GitHub Push エラー", r[1])))
        def _w():
            try:
                subprocess.run(["git", "add", "base_dict.json"], cwd=str(DEV_REPO_DIR), check=True, capture_output=True, text=True)
                cm = subprocess.run(["git", "commit", "-m", f"Update base_dict.json (v{ver.strip()})"], cwd=str(DEV_REPO_DIR), capture_output=True, text=True)
                if cm.returncode != 0 and "nothing to commit" not in (cm.stdout + cm.stderr): raise RuntimeError(cm.stderr or cm.stdout)
                ps = subprocess.run(["git", "push"], cwd=str(DEV_REPO_DIR), check=True, capture_output=True, text=True)
                bridge.ready.emit((True, (ps.stdout + ps.stderr).strip() or "git push 完了"))
            except Exception as e:
                bridge.ready.emit((False, str(e)))
        threading.Thread(target=_w, daemon=True).start()


    def _check_github_updates(self, silent: bool = False):
        import urllib.request
        repo = self._get_github_repo()
        api_url = f"https://api.github.com/repos/{repo}/releases/latest"
        if not silent: self._flash_status("アプリの最新バージョンを確認中...")
        bridge = _SimpleBridge(self)
        self._gh_rel_bridge = bridge
        def _pv(v): return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)
        def _on_c(payload):
            ok, info = payload
            if not ok:
                if not silent: QMessageBox.information(self, "アップデート確認", f"最新のリリース情報を取得できませんでした:\n{info}")
                return
            tag, body, zip_url, html_url = info["tag"], info["body"], info["zip_url"], info["html_url"]
            if _pv(tag) > _pv(APP_VERSION):
                if QMessageBox.question(self, "アップデートのお知らせ", f"新バージョン（{tag}）が公開されています（現在: v{APP_VERSION}）。\n\n{body[:350]}\n\n今すぐ更新しますか？") == QMessageBox.Yes:
                    if getattr(sys, "frozen", False) and zip_url: self._download_and_apply_app_update(zip_url, tag)
                    else:
                        import webbrowser
                        webbrowser.open(html_url)
            elif not silent:
                QMessageBox.information(self, "最新です", f"現在の Word Picks（v{APP_VERSION}）は最新バージョンです。")
        bridge.ready.connect(_on_c)
        def _w():
            try:
                req = urllib.request.Request(api_url, headers={"User-Agent": "WordPicks-Updater/1.0"})
                with urllib.request.urlopen(req, timeout=4.0) as r: rel = json.loads(r.read().decode("utf-8"))
                zu = next((str(a.get("browser_download_url")) for a in (rel.get("assets") or []) if str(a.get("browser_download_url", "")).endswith(".zip")), "")
                bridge.ready.emit((True, {"tag": str(rel.get("tag_name") or ""), "body": str(rel.get("body") or ""), "zip_url": zu, "html_url": str(rel.get("html_url") or f"https://github.com{repo}/releases")}))
            except Exception as e:
                bridge.ready.emit((False, str(e)))
        threading.Thread(target=_w, daemon=True).start()


    def _download_and_apply_app_update(self, zip_url: str, tag: str):
        import urllib.request, tempfile, zipfile, subprocess
        self._flash_status(f"アップデート（{tag}）をダウンロード中...")
        bridge = _SimpleBridge(self)
        self._gh_dl_bridge = bridge
        def _on_d(p):
            ok, val = p
            if not ok: return QMessageBox.warning(self, "ダウンロード失敗", str(val))
            app_b = Path(sys.executable).resolve().parents[2]
            if not str(app_b).endswith(".app"): return QMessageBox.information(self, "完了", f"保存先: {val}")
            sh_p = Path(tempfile.gettempdir()) / "update_word_picks.sh"
            sh_p.write_text("\n".join(["#!/bin/bash", "sleep 1.5", f'rm -rf "{app_b}"', f'cp -R "{val}" "{app_b}"', f'open "{app_b}"', ""]), encoding="utf-8")
            sh_p.chmod(0o755)
            subprocess.Popen(["/bin/bash", str(sh_p)])
            QApplication.quit()
        bridge.ready.connect(_on_d)
        def _w():
            try:
                td = Path(tempfile.mkdtemp(prefix="wordpicks_upd_"))
                zp = td / "update.zip"
                urllib.request.urlretrieve(zip_url, str(zp))
                with zipfile.ZipFile(zp, "r") as zf: zf.extractall(td / "ex")
                apps = list((td / "ex").rglob("*.app"))
                if not apps: raise RuntimeError(".app が見つかりません")
                bridge.ready.emit((True, str(apps[0])))
            except Exception as e:
                bridge.ready.emit((False, str(e)))
        threading.Thread(target=_w, daemon=True).start()




class _SimpleBridge(QObject):
    ready = Signal(object)








    def _toggle_hint_setting(self, key: str, checked: bool):
        self.settings.setValue(key, bool(checked))
        self.settings.sync()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._refresh_drawer_lists()

    def _manual_learn_dialog(self):
        dlg = LinkWordDialog(self, seed_text=self.search_input.text().strip())
        if dlg.exec() == QDialog.Accepted:
            w1, w2 = dlg.inp_left.text().strip(), dlg.inp_right.text().strip()
            if w1 and w2:
                for d_obj, f_path in [(self.user_dict, USER_DICT_FILE), (self.shared_dict, SHARED_DICT_FILE)]:
                    lst = d_obj.setdefault("ja_to_en", {}).setdefault(w1, [])
                    if w2 not in lst:
                        lst.append(w2)
                    f_path.write_text(json.dumps(d_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                self._rebuild_lookup_tables()
                self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
                self._flash_status(f"紐付け完了: {w1} ⇔ {w2}")

    def _toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.temp_unpinned = False
        self.settings.setValue("is_pinned", self.is_pinned)
        self._apply_pin_state()

    def _apply_pin_state(self):
        z_scale = max(0.75, min(2.00, getattr(self, "zoom_pct", 100) / 100.0))
        hdr_sz = int(round(28 * z_scale))
        hdr_r = int(round(7 * z_scale))
        ic_sz = int(round(19 * z_scale))
        flags = self.windowFlags()
        has_top = bool(flags & Qt.WindowStaysOnTopHint)
        if bool(self.is_pinned and not self.temp_unpinned) == has_top:
            return
        active_pin = self.is_pinned and not self.temp_unpinned
        self.pin_btn.setFixedSize(hdr_sz, hdr_sz)
        self.pin_btn.setIconSize(QSize(ic_sz, ic_sz))
        if active_pin:
            self.setWindowFlags(flags | Qt.WindowStaysOnTopHint)
            self.pin_btn.setStyleSheet(f"background-color: {ACCENT_BLUE}; border: none; border-radius: {hdr_r}px; padding: 0px;")
        else:
            self.setWindowFlags(flags & ~Qt.WindowStaysOnTopHint)
            btn_bg = "#444A57" if self.dark_mode else "#E2E5EB"
            self.pin_btn.setStyleSheet(f"background-color: {btn_bg}; border: none; border-radius: {hdr_r}px; padding: 0px;")
        apply_soft_shadow(self.pin_btn, self.dark_mode)
        self.pin_btn.setIcon(make_vector_icon("pin", "#FFFFFF" if active_pin else ("#F8FAFC" if self.dark_mode else "#334155")))
        self.show()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._apply_theme_and_styles(drag_hover=True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._apply_theme_and_styles(drag_hover=False)

    def dropEvent(self, event):
        self._apply_theme_and_styles(drag_hover=False)
        urls = event.mimeData().urls()
        if urls:
            self._start_indexing(urls[0].toLocalFile())

    def _prompt_import_target_db(self, source_name: str):
        from qt_compat import QDialog, QVBoxLayout, QRadioButton, QLineEdit, QDialogButtonBox, QLabel
        active_p = self._get_active_db_path()
        cur_name = "メインライブラリ"
        try:
            meta = json.loads(active_p.read_text(encoding="utf-8")).get("_db_meta") or {}
            if meta.get("name"):
                cur_name = meta["name"]
        except Exception:
            pass
        dlg = QDialog(self)
        dlg.setWindowTitle("取り込み先データベースの選択")
        dlg.setMinimumWidth(360)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f"取り込み元: {source_name}"))
        rb_merge = QRadioButton(f"現在のデータベース（{cur_name}）に統合する")
        rb_new = QRadioButton("新しいデータベースを作成して取り込む")
        rb_merge.setChecked(True)
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("新しいデータベース名（例: 会社用SFX / 個人用）")
        name_edit.setEnabled(False)
        rb_new.toggled.connect(name_edit.setEnabled)
        lay.addWidget(rb_merge)
        lay.addWidget(rb_new)
        lay.addWidget(name_edit)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.Accepted:
            return None
        if rb_new.isChecked():
            import time as _t_db
            new_id = f"db_{int(_t_db.time())}"
            new_name = name_edit.text().strip() or f"ライブラリ_{int(_t_db.time()) % 10000}"
            new_p = DB_DIR / f"{new_id}.json"
            self.settings.setValue("active_db_id", new_id)
            return (new_p, new_name, True)
        return (active_p, cur_name, False)

    def _start_indexing(self, path_str: str):
        p = Path(path_str)
        if not p.exists():
            return
        choice = self._prompt_import_target_db(p.name)
        if choice is None:
            return
        target_db_path, db_name, create_new = choice
        if hasattr(self, "db_combo"):
            self.db_combo.setEnabled(False)
        self.worker = IndexWorker(
            path_str,
            include_wav_meta=True,
            target_db_path=target_db_path,
            db_name=db_name,
            create_new=create_new,
        )
        self.worker.progress.connect(self._flash_status)
        self.worker.finished_ok.connect(self._on_indexing_done)
        self.worker.start()

    def _on_indexing_done(self, msg: str):
        if hasattr(self, "db_combo"):
            self.db_combo.setEnabled(True)
        for ca in ("_cache__find_candidates", "_cache__get_cooccurrence_items", "_sorted_local_vocab", "_full_vocab_bigram_idx"):
            v = getattr(self, ca, None)
            if isinstance(v, dict):
                v.clear()
            else:
                setattr(self, ca, None)
        self._load_all_data()
        self.__dict__.setdefault("_db_memory_cache", {}).clear()
        self._update_db_catalog_entry(self._get_active_db_path(), self.index_data)
        self._refresh_db_combo()
        self._refresh_drawer_lists()
        self._update_suggestions(self.search_input.text() or getattr(self, "_override_bg_query", ""))
        self._flash_status(msg)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if str(STORAGE_DIR).startswith("/Volumes/") and getattr(sys, "frozen", False):
        _p_icon = Path(sys.executable).resolve().parent.parent / "Resources/WordPicks_Portable.icns"
        if _p_icon.exists():
            from qt_compat import QIcon
            app.setWindowIcon(QIcon(str(_p_icon)))
    win = SoundPickApp()
    win.show()
    sys.exit(app.exec())
