import csv
import json
import os
import re
import struct
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

STOP_WORDS = {
    "the", "and", "of", "to", "a", "in", "on", "with", "for", "at", "by", "from",
    "sound", "sfx", "effect", "audio", "wav", "aif", "aiff", "mono", "stereo", "mix", "ver", "version"
}

# 検索ヒット自体は許可しつつ、ランキング重み・共起スコアの上位独占を防ぐ仮ファイル名由来ワード
LOW_WEIGHT_NOISE_WORDS = {
    "audio", "file", "オーディオ", "ファイル", "オーディオファイル",
    "track", "untitled", "名称未設定", "rec", "bounce", "export", "master", "test", "new"
}

DEFAULT_BASE_DICT = {
    "version": "1.1.0",
    "en_synonyms": {
        "fs": ["footsteps", "steps", "walk"],
        "footsteps": ["fs", "steps", "walk"],
        "imp": ["impact", "hit", "crash"],
        "impact": ["imp", "hit", "crash"],
        "amb": ["ambience", "atmosphere", "bg"],
        "ambience": ["amb", "atmosphere", "bg"],
        "bg": ["background", "ambience", "amb"],
        "veh": ["vehicle", "car", "auto"],
        "vehicle": ["veh", "car", "auto"],
        "exp": ["explosion", "blast", "boom"],
        "explosion": ["exp", "blast", "boom"],
        "whsh": ["whoosh", "swish"],
        "whoosh": ["whsh", "swish", "woosh"],
        "fol": ["foley"],
        "foley": ["fol"],
        "bonnet": ["hood"],
        "hood": ["bonnet"]
    },
    "nuances": {},
    "ja_to_en": {
        "ドア": ["door", "dor", "doa"], "扉": ["door"], "とびら": ["door"],
        "木": ["wood", "wooden"], "木製": ["wooden", "wood"],
        "金属": ["metal", "metallic"], "鉄": ["iron", "metal"], "メタル": ["metal", "metallic"],
        "閉める": ["close", "shut", "slam"], "バタン": ["slam", "bang", "shut"],
        "開ける": ["open"], "ガチャ": ["latch", "handle", "rattle"],
        "足音": ["footsteps", "steps", "walk", "asioto"], "歩く": ["walk", "footsteps"], "走る": ["run", "running"],
        "風": ["wind", "breeze", "gust", "kaze"], "ビュー": ["howl", "gust", "whoosh"],
        "雨": ["rain", "rainfall", "ame"], "雷": ["thunder", "lightning", "kaminari"],
        "衝撃": ["impact", "hit", "crash"], "ドン": ["thud", "boom", "impact"], "インパクト": ["impact"],
        "爆発": ["explosion", "blast", "boom", "bakuhatsu"], "銃": ["gun", "gunshot", "rifle"],
        "水": ["water", "splash", "liquid", "mizu"], "波": ["wave", "ocean", "surf"],
        "車": ["car", "vehicle", "auto", "kuruma"], "エンジン": ["engine", "motor"],
        "環境音": ["ambience", "atmosphere", "background", "bg"], "街": ["city", "urban", "street"],
        "森": ["forest", "woods", "nature"], "鳥": ["bird", "birds", "chirp"],
        "ボタン": ["button", "click", "switch"], "UI": ["ui", "interface", "beep"],
        "ストレッチャー": ["stretcher", "storecha", "strechaa", "strch"],
        "救急車": ["ambulance", "siren", "kyukyusha"], "サイレン": ["siren", "alarm"],
        "ガラス": ["glass", "shatter"], "割れる": ["break", "smash", "shatter", "crash"],
        "紙": ["paper", "rustle"], "布": ["cloth", "fabric", "rustle"],
        "クローズ": ["close"], "オープン": ["open"], "ウッド": ["wood", "wooden"],
        "ヘビー": ["heavy"], "ライト": ["light"], "ソフト": ["soft"], "ハード": ["hard"],
        "ウーッシュ": ["whoosh", "woosh"], "スウィッシュ": ["swish", "whoosh"]
    }
}

KANA_ROMAJI = {
    "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o",
    "カ": "ka", "キ": "ki", "ク": "ku", "ケ": "ke", "コ": "ko",
    "サ": "sa", "シ": "shi", "ス": "su", "セ": "se", "ソ": "so",
    "タ": "ta", "チ": "chi", "ツ": "tsu", "テ": "te", "ト": "to",
    "ナ": "na", "ニ": "ni", "ヌ": "nu", "ネ": "ne", "ノ": "no",
    "ハ": "ha", "ヒ": "hi", "フ": "fu", "ヘ": "he", "ホ": "ho",
    "マ": "ma", "ミ": "mi", "ム": "mu", "メ": "me", "モ": "mo",
    "ヤ": "ya", "ユ": "yu", "ヨ": "yo",
    "ラ": "ra", "リ": "ri", "ル": "ru", "レ": "re", "ロ": "ro",
    "ワ": "wa", "ヲ": "wo", "ン": "n",
    "ガ": "ga", "ギ": "gi", "グ": "gu", "ゲ": "ge", "ゴ": "go",
    "ザ": "za", "ジ": "ji", "ズ": "zu", "ゼ": "ze", "ゾ": "zo",
    "ダ": "da", "ヂ": "ji", "ヅ": "zu", "デ": "de", "ド": "do",
    "バ": "ba", "ビ": "bi", "ブ": "bu", "ベ": "be", "ボ": "bo",
    "パ": "pa", "ピ": "pi", "プ": "pu", "ペ": "pe", "ポ": "po",
    "キャ": "kya", "キュ": "kyu", "キョ": "kyo",
    "シャ": "sha", "シュ": "shu", "ショ": "sho",
    "チャ": "cha", "チュ": "chu", "チョ": "cho",
    "ニャ": "nya", "ニュ": "nyu", "ニョ": "nyo",
    "ヒャ": "hya", "ヒュ": "hyu", "ヒョ": "hyo",
    "ミャ": "mya", "ミュ": "myu", "ミョ": "myo",
    "リャ": "rya", "リュ": "ryu", "リョ": "ryo",
    "ギャ": "gya", "ギュ": "gyu", "ギョ": "gyo",
    "ジャ": "ja", "ジュ": "ju", "ジョ": "jo",
    "ビャ": "bya", "ビュ": "byu", "ビョ": "byo",
    "ピャ": "pya", "ピュ": "pyu", "ピョ": "pyo",
    "ティ": "ti", "ディ": "di", "ファ": "fa", "フィ": "fi", "フェ": "fe", "フォ": "fo",
    "ヴァ": "va", "ヴィ": "vi", "ヴ": "vu", "ヴェ": "ve", "ヴォ": "vo", "ー": ""
}

def resolve_storage_dir() -> Path:
    """開発用(/Dev/)と配布用外付けSSD環境を判別し、データ保存先を自動決定する"""
    if getattr(sys, "frozen", False):
        exe_path = Path(sys.executable).resolve()
        if sys.platform == "darwin" and ".app" in str(exe_path):
            app_base = next((p.parent for p in exe_path.parents if p.suffix == ".app"), exe_path.parent)
        else:
            app_base = exe_path.parent
    else:
        app_base = Path(__file__).resolve().parent

    # /Dev/ 配下での開発時はローカル共有領域を使用し、本番外付けSSD配置時のみ同階層の launcher_data を使う
    is_dev = "/Dev/" in str(app_base)
    win_external = False
    if sys.platform == "win32" and not is_dev:
        drive = getattr(app_base, "drive", "").upper()
        if drive and drive != "C:":
            win_external = True
        try:
            import ctypes
            if drive and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 2:
                win_external = True
        except Exception:
            pass
    is_external = (not is_dev and (str(app_base).startswith("/Volumes/") or win_external)) or (app_base / "launcher_data").exists()
    if is_external:
        data_dir = app_base / "launcher_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir

    shared = Path("/Users/Shared/iKonLab_Word_Picks") if sys.platform == "darwin" else Path("C:/Users/Public/iKonLab_Word_Picks")
    try:
        shared.mkdir(parents=True, exist_ok=True)
        test_f = shared / ".write_test"
        test_f.touch()
        test_f.unlink()
        return shared
    except Exception:
        fallback = Path.home() / ".ikonlab_soundpick"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

def sync_gossip_dictionaries(local_dir: Path) -> int:
    """別Macの外付けSSDが接続された際、学習済み辞書(shared_dict.json)を双方向マージする"""
    if sys.platform != "darwin":
        return 0
    vols = Path("/Volumes")
    if not vols.exists():
        return 0

    local_shared_file = local_dir / "shared_dict.json"
    local_data = {"ja_to_en": {}}
    if local_shared_file.exists():
        try:
            local_data = json.loads(local_shared_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    merged_count = 0
    for vol in vols.iterdir():
        # 開発用ボリューム自体は誤同期防止のため除外
        if not vol.is_dir() or vol.name.startswith(".") or vol.name == "iKonLab_SFX_Hub":
            continue
        candidates = [vol / "launcher_data"]
        try:
            for sub in vol.iterdir():
                if sub.is_dir() and not sub.name.startswith("."):
                    candidates.append(sub / "launcher_data")
        except Exception:
            continue
        for ext_dir in candidates:
            if ext_dir.is_dir() and ext_dir.resolve() != local_dir.resolve():
                ext_file = ext_dir / "shared_dict.json"
                if ext_file.exists():
                    try:
                        ext_data = json.loads(ext_file.read_text(encoding="utf-8"))
                        changed = False
                        for ja, en_list in ext_data.get("ja_to_en", {}).items():
                            cur = local_data["ja_to_en"].setdefault(ja, [])
                            for en in en_list:
                                if en not in cur:
                                    cur.append(en)
                                    changed = True
                        for ja, en_list in local_data.get("ja_to_en", {}).items():
                            cur = ext_data.setdefault("ja_to_en", {}).setdefault(ja, [])
                            for en in en_list:
                                if en not in cur:
                                    cur.append(en)
                                    changed = True
                        for fav in ext_data.get("favorites", []):
                            cur_favs = local_data.setdefault("favorites", [])
                            if fav not in cur_favs:
                                cur_favs.append(fav)
                                changed = True
                        for fav in local_data.get("favorites", []):
                            cur_favs = ext_data.setdefault("favorites", [])
                            if fav not in cur_favs:
                                cur_favs.append(fav)
                                changed = True
                        if changed:
                            local_shared_file.write_text(json.dumps(local_data, ensure_ascii=False, indent=2), encoding="utf-8")
                            ext_file.write_text(json.dumps(ext_data, ensure_ascii=False, indent=2), encoding="utf-8")
                            merged_count += 1
                    except Exception:
                        pass
    return merged_count

def to_katakana(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(chr(ord(c) + 0x60) if 0x3041 <= ord(c) <= 0x3096 else c for c in text)

def kana_to_romaji_variants(text: str) -> list:
    """カタカナ英語（メタル->metal等）の末尾母音脱落やL/R揺れパターンを複数生成する"""
    kata = to_katakana(text)
    out, i = [], 0
    while i < len(kata):
        if kata[i] == "ッ" and i + 1 < len(kata):
            nxt = KANA_ROMAJI.get(kata[i + 1], "")
            if nxt:
                out.append(nxt[0])
            i += 1
            continue
        if i + 1 < len(kata) and kata[i:i + 2] in KANA_ROMAJI:
            out.append(KANA_ROMAJI[kata[i:i + 2]])
            i += 2
        elif kata[i] in KANA_ROMAJI:
            out.append(KANA_ROMAJI[kata[i]])
            i += 1
        else:
            out.append(kata[i])
            i += 1
    base = "".join(out).lower()
    variants = {base}
    stripped = re.sub(r'[uo]$', '', base)
    variants.add(stripped)
    variants.add(stripped.replace("r", "l"))
    variants.add(base.replace("r", "l"))
    variants.add(
        stripped.replace("su", "s").replace("to", "t").replace("do", "d")
        .replace("ku", "k").replace("gu", "g").replace("bu", "b").replace("pu", "p")
    )
    return [v for v in variants if len(v) >= 2]

def consonant_skeleton(word: str) -> str:
    """母音を除いた子音骨格を生成（カタカナ英語と英単語の綴り揺れ照合に使用）"""
    w = re.sub(r'[^a-z]', '', word.lower())
    if not w:
        return ""
    w = w.replace("tch", "ch").replace("ck", "k").replace("ph", "f").replace("sh", "s").replace("th", "t")
    dedup = [w[0]]
    for c in w[1:]:
        if c != dedup[-1]:
            dedup.append(c)
    s = "".join(dedup)
    return (s[0] + re.sub(r'[aeiouy]', '', s[1:]))[:6]

def tokenize_mixed(text: str) -> list:
    if not text:
        return []
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r'\.(wav|aif|aiff|mp3|flac|ogg)$', '', text, flags=re.IGNORECASE)
    chunks = re.findall(r'[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]+|[a-zA-Z0-9]+', text)
    tokens = []
    for ch in chunks:
        if ch.isascii():
            sub_words = re.findall(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+', ch)
            for sw in sub_words:
                low = sw.lower()
                if len(low) >= 2 and low not in STOP_WORDS and not low.isdigit():
                    tokens.append(low)
        else:
            tokens.append(ch)
            kata = to_katakana(ch)
            if kata != ch:
                tokens.append(kata)
            for sub_ja in re.findall(r'[\u4E00-\u9FFF]{2,}|[\u30A0-\u30FF]{2,}|[\u3040-\u309F]{2,}', ch):
                if sub_ja != ch:
                    tokens.append(sub_ja)
                    sk = to_katakana(sub_ja)
                    if sk != sub_ja:
                        tokens.append(sk)
    return list(dict.fromkeys(tokens))

def _decode_meta_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    if b"\x00" in raw[:32]:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                s = raw.decode(enc)
                if len(s.strip()) >= 2:
                    return s
            except Exception:
                pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp932", errors="ignore")
        except Exception:
            return raw.decode("utf-8", errors="ignore")

def read_wav_metadata_fast(filepath: Path) -> str:
    extracted = []
    try:
        fsize = filepath.stat().st_size
        with open(filepath, "rb") as f:
            header = f.read(12)
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return ""
            bytes_read = 12
            while bytes_read < 65536:
                ch_hdr = f.read(8)
                if len(ch_hdr) < 8:
                    break
                ch_id, ch_size = ch_hdr[:4], struct.unpack("<I", ch_hdr[4:8])[0]
                bytes_read += 8
                if ch_id == b"data":
                    data_end = 12 + bytes_read - 8 + ch_size + (ch_size % 2)
                    if 0 < data_end < fsize and (fsize - data_end) <= 262144:
                        f.seek(data_end)
                        tail_buf = f.read(65536)
                        for tag in (b"bext", b"iXML", b"LIST", b"id3 ", b"ID3 "):
                            pos = tail_buf.find(tag)
                            if pos != -1:
                                txt_tail = _decode_meta_bytes(tail_buf[pos + 8:pos + 16384])
                                clean_t = re.sub(r'[\x00-\x1F]+', ' ', re.sub(r'<[^>]+>', ' ', txt_tail))
                                extracted.append(clean_t)
                    break
                if ch_id in (b"bext", b"iXML", b"LIST", b"id3 ", b"ID3 "):
                    data = f.read(min(ch_size, 32768))
                    txt_chunk = _decode_meta_bytes(data)
                    clean = re.sub(r'[\x00-\x1F]+', ' ', re.sub(r'<[^>]+>', ' ', txt_chunk))
                    extracted.append(clean)
                    if ch_size > len(data):
                        f.seek(ch_size - len(data), 1)
                else:
                    f.seek(ch_size, 1)
                if ch_size % 2 == 1:
                    f.seek(1, 1)
                bytes_read += ch_size
    except Exception:
        pass
    return " ".join(extracted)


class IndexBuilder:
    def __init__(self, existing_index_path: Path = None):
        self.fn_counts = Counter()
        self.folder_counts = Counter()
        self.meta_counts = Counter()
        self.co_fn = defaultdict(Counter)
        self.co_all = defaultdict(Counter)
        self.pair_counts = Counter()
        # AND絞り込み時の正確な残りヒット数(積集合)を計算するためのドキュメントID逆引き
        self.word_docs = defaultdict(list)
        self.doc_seq = 0
        # 複数DB合算時に同じ音源が二重カウントされるのを防ぐ固有IDセット
        self.seen_ids = set()

        if existing_index_path and existing_index_path.exists():
            try:
                old = json.loads(existing_index_path.read_text(encoding="utf-8"))
                self.fn_counts.update(old.get("fn_counts", {}))
                self.folder_counts.update(old.get("folder_counts", {}))
                self.meta_counts.update(old.get("meta_counts", {}))
                self.seen_ids = set(old.get("seen_ids", []))
                self.pair_counts.update(old.get("pair_counts", {}))
                for w, docs in old.get("word_docs", {}).items():
                    self.word_docs[w].extend(docs)
                if self.word_docs:
                    self.doc_seq = max((max(d) for d in self.word_docs.values() if d), default=-1) + 1
                for w, lst in old.get("co_fn", {}).items():
                    for idx, cw in enumerate(lst):
                        self.co_fn[w][cw] += max(1, 60 - idx)
                for w, lst in old.get("co_all", {}).items():
                    for idx, cw in enumerate(lst):
                        self.co_all[w][cw] += max(1, 60 - idx)
            except Exception:
                pass

    def _add_record(self, filename: str, folder_str: str, meta_str: str, fp_id: str = ""):
        if fp_id:
            if fp_id in self.seen_ids:
                return
            self.seen_ids.add(fp_id)

        fn_t = tokenize_mixed(filename)
        fd_t = tokenize_mixed(folder_str)
        mt_t = tokenize_mixed(meta_str)
        for t in fn_t: self.fn_counts[t] += 1
        for t in fd_t: self.folder_counts[t] += 1
        for t in mt_t: self.meta_counts[t] += 1

        for i in range(len(fn_t)):
            for j in range(i + 1, min(i + 6, len(fn_t))):
                self.co_fn[fn_t[i]][fn_t[j]] += 1
                self.co_fn[fn_t[j]][fn_t[i]] += 1

        all_t = list(dict.fromkeys(fn_t + mt_t))
        doc_id = self.doc_seq
        self.doc_seq += 1
        for w in set(all_t + fd_t):
            self.word_docs[w].append(doc_id)

        for i in range(len(all_t)):
            for j in range(i + 1, min(i + 10, len(all_t))):
                w1, w2 = all_t[i], all_t[j]
                self.co_all[w1][w2] += 1
                self.co_all[w2][w1] += 1
                pair_k = f"{w1}|{w2}" if w1 < w2 else f"{w2}|{w1}"
                self.pair_counts[pair_k] += 1

    def parse_soundminer_tsv(self, tsv_path: str, progress_cb=None):
        with open(tsv_path, mode="r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for idx, row in enumerate(reader):
                fname = row.get("Filename", "")
                pathname = row.get("Pathname", "") or row.get("Folder", "")
                dur = row.get("Duration", "")
                fp_id = f"SM:{fname}|{dur}|{pathname}"
                parent_dir = str(Path(pathname).parent) if pathname else ""
                meta_parts = [
                    row.get("Description", ""), row.get("Keywords", ""),
                    row.get("Category", ""), row.get("SubCategory", ""),
                    row.get("FXName", ""), row.get("Description_J", ""), row.get("SubCategory_J", "")
                ]
                self._add_record(fname, parent_dir, " ".join(meta_parts), fp_id)
                if progress_cb and idx % 2000 == 0:
                    progress_cb(idx)

    def parse_audio_folder(self, root_dir: str, include_wav_meta: bool = True, progress_cb=None):
        exts = {".wav", ".aif", ".aiff", ".mp3", ".flac"}
        count = 0
        for dirpath, _, filenames in os.walk(root_dir):
            rel_dir = os.path.relpath(dirpath, root_dir)
            folder_str = "" if rel_dir == "." else rel_dir
            for fn in filenames:
                p = Path(dirpath) / fn
                if p.suffix.lower() not in exts:
                    continue
                try:
                    fsize = p.stat().st_size
                except Exception:
                    fsize = 0
                fp_id = f"FS:{fn}|{fsize}|{folder_str}"
                meta_str = read_wav_metadata_fast(p) if (include_wav_meta and p.suffix.lower() == ".wav") else ""
                self._add_record(fn, folder_str, meta_str, fp_id)
                count += 1
                if progress_cb and count % 500 == 0:
                    progress_cb(count)

    def export_index(self, output_path: Path):
        all_vocab = set(self.fn_counts.keys()) | set(self.folder_counts.keys()) | set(self.meta_counts.keys())
        skeleton_map = defaultdict(list)
        for word in all_vocab:
            if word.isascii():
                sk = consonant_skeleton(word)
                if len(sk) >= 2:
                    skeleton_map[sk].append(word)
        data = {
            "fn_counts": dict(self.fn_counts),
            "folder_counts": dict(self.folder_counts),
            "meta_counts": dict(self.meta_counts),
            "seen_ids": list(self.seen_ids),
            "skeleton_map": dict(skeleton_map),
            "co_fn": {w: [k for k, _ in c.most_common(60)] for w, c in self.co_fn.items()},
            "co_all": {w: [k for k, _ in c.most_common(60)] for w, c in self.co_all.items()},
            "pair_counts": {k: v for k, v in self.pair_counts.items() if v >= 1},
            "word_docs": dict(self.word_docs)
        }
        output_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

def create_demo_index(output_path: Path):
    b = IndexBuilder()
    samples = [
        ("DOORWood_Close_Slam_01.wav", "01_Doors/Wood", "Wooden door close slam heavy impact"),
        ("DOR_Heavy_02.wav", "Old_Library/Door", ""),
        ("DOA_03.wav", "JP_Old_SFX", ""),
        ("DOOOR_Creak.wav", "Old_Library", ""),
        ("ドア閉まる_木製.wav", "日本語効果音/ドア", "木の扉がバタンと閉まる"),
        ("扉_ギシギシ.wav", "日本語効果音/ドア", "古い木の扉の軋み"),
        ("Hospital_Stretcher_Roll_01.wav", "Medical/Hospital", "Stretcher wheels rolling corridor"),
        ("storecha_idou.wav", "JP_Medical", ""),
        ("strechaa_02.wav", "JP_Medical", ""),
        ("ストレッチャー移動.wav", "日本語効果音/病院", "救急車のストレッチャー"),
        ("Metal_Impact_Heavy_01.wav", "Impacts/Metal", "Heavy metal door slam impact")
    ]
    for fn, fd, mt in samples:
        b._add_record(fn, fd, mt, f"DEMO:{fn}")
    b.export_index(output_path)

# 外部ライブラリ(pykakasi等)に依存せず配布環境でも100%動作させるための内蔵読み辞書
KANJI_HEAD_READINGS = {
    "交": "こう", "渋": "しぶ", "新": "しん", "東": "とう", "駅": "えき",
    "電": "でん", "車": "くるま", "踏": "ふみ", "街": "まち", "雑": "ざっ",
    "群": "ぐん", "人": "ひと", "足": "あし", "歩": "ある", "走": "はし",
    "ドア": "どあ", "扉": "とびら", "窓": "まど", "鍵": "かぎ", "開": "あ", "閉": "し",
    "爆": "ばく", "銃": "じゅう", "撃": "げき", "衝": "しょう", "殴": "なぐ", "打": "だ",
    "剣": "けん", "刀": "かたな", "斬": "ざん", "風": "かぜ", "雨": "あめ", "雷": "かみなり",
    "水": "みず", "波": "なみ", "火": "ひ", "炎": "ほのお", "森": "もり", "鳥": "とり",
    "犬": "いぬ", "猫": "ねこ", "虫": "むし", "警": "けい", "救": "きゅう", "病": "びょう",
    "木": "き", "金": "きん", "鉄": "てつ", "石": "いし", "紙": "かみ", "布": "ぬの",
    "割": "わ", "壊": "こわ", "落": "お", "飛": "と", "機械": "きかい", "警報": "けいほう"
}

WORD_READINGS = {
    "交差点": "こうさてん", "交通": "こうつう", "交番": "こうばん",
    "渋谷": "しぶや", "新宿": "しんじゅく", "新幹線": "しんかんせん",
    "駅前": "えきまえ", "駅": "えき", "踏切": "ふみきり", "雑踏": "ざっとう",
    "自動車": "じどうしゃ", "電車": "でんしゃ", "救急車": "きゅうきゅうしゃ",
    "パトカー": "ぱとかー", "消防車": "しょうぼうしゃ", "信号": "しんごう"
}

def get_japanese_reading(text: str) -> str:
    """日本語(漢字・カタカナ)をひらがな読みに変換し、未確定かな入力との前方一致を可能にする"""
    if not text:
        return ""
    if text in WORD_READINGS:
        return WORD_READINGS[text]
    hira = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ン" else c for c in text)
    if all("ぁ" <= c <= "ん" or c == "ー" for c in hira):
        return hira
    return "".join(KANJI_HEAD_READINGS.get(ch, ch) for ch in hira)

def japanese_to_romaji_list(ja_word: str) -> list:
    res = set()
    kanji_readings = {
        "殴る": ["naguru", "naguri", "ナグル", "ナグリ"],
        "扉": ["tobira", "トビラ"],
        "足音": ["ashioto", "asioto", "アシオト"],
        "衝撃": ["shougeki", "shogeki", "ショウゲキ"],
        "爆発": ["bakuhatsu", "bakuhatu", "バクハツ"],
        "救急車": ["kyuukyuusha", "kyukyusha", "キュウキュウシャ"],
        "環境音": ["kankyouon", "kankyon", "カンキョウオン"],
        "割れる": ["wareru", "ware", "ワレル"],
        "閉める": ["shimeru", "simeru", "シメル"],
        "開ける": ["akeru", "アケル"]
    }
    if ja_word in kanji_readings:
        res.update(kanji_readings[ja_word])
    for v in kana_to_romaji_variants(ja_word):
        if v.isascii():
            res.add(v)
    res.add(to_katakana(ja_word))
    return list(res)


def english_to_pseudo_kana(word: str) -> str:
    """任意の英単語を汎用発音ルールで近似カタカナ音に変換する（未知語・ローマ字スペルゆれ対応）"""
    w = re.sub(r'[^a-zA-Z]', '', word).lower()
    if not w:
        return ""
    rules = [
        (r'tcher$', 'ッチャー'), (r'tch', 'ッチ'), (r'tion$', 'ション'), (r'sion$', 'ジョン'),
        (r'^(kn|gn|pn)', 'ン'), (r'^wr', 'ラ'), (r'gh', ''), (r'ph', 'フ'),
        (r'sh', 'シュ'), (r'ch', 'チ'), (r'th', 'ス'), (r'ck', 'ック'), (r'qu', 'ク'),
        (r'(er|or|ar|ur|ir)$', 'ー'), (r'(ee|ea)', 'イー'), (r'(oo|ou)', 'ウー'),
        (r'str', 'ストラ'), (r'spr', 'スプラ'), (r'scr', 'スクラ'),
        (r'st', 'スト'), (r'sp', 'スプ'), (r'sc|sk', 'スク'), (r'tr', 'トラ'), (r'dr', 'ドラ'),
        (r'cl|cr', 'クラ'), (r'gl|gr', 'グラ'), (r'pl|pr', 'プラ'), (r'bl|br', 'ブラ'), (r'fl|fr', 'フラ'),
        (r'([bcdfghjklmnpqrstvwxyz])\1', r'ッ\1'),
        (r'ca|ka', 'カ'), (r'ci|si|ce|se', 'シ'), (r'co|ko', 'コ'), (r'cu|ku', 'ク'), (r'c|k', 'ク'),
        (r'ga', 'ガ'), (r'gi|ge|j', 'ジ'), (r'go', 'ゴ'), (r'gu|g', 'グ'),
        (r'sa', 'サ'), (r'su', 'ス'), (r'so', 'ソ'), (r's', 'ス'),
        (r'za', 'ザ'), (r'zi|ze|z', 'ズ'), (r'zo', 'ゾ'),
        (r'ta', 'タ'), (r'ti', 'ティ'), (r'tu', 'チュ'), (r'te', 'テ'), (r'to', 'ト'), (r't', 'ト'),
        (r'da', 'ダ'), (r'di', 'ディ'), (r'du', 'デュ'), (r'de', 'デ'), (r'do', 'ド'), (r'd', 'ド'),
        (r'na', 'ナ'), (r'ni', 'ニ'), (r'nu', 'ヌ'), (r'ne', 'ネ'), (r'no', 'ノ'), (r'n', 'ン'),
        (r'ha', 'ハ'), (r'hi', 'ヒ'), (r'hu|fu', 'フ'), (r'he', 'ヘ'), (r'ho', 'ホ'), (r'h', ''),
        (r'ba|va', 'バ'), (r'bi|vi', 'ビ'), (r'bu|vu', 'ブ'), (r'be|ve', 'ベ'), (r'bo|vo', 'ボ'), (r'b|v', 'ブ'),
        (r'pa', 'パ'), (r'pi', 'ピ'), (r'pu', 'プ'), (r'pe', 'ペ'), (r'po', 'ポ'), (r'p', 'プ'),
        (r'ma', 'マ'), (r'mi', 'ミ'), (r'mu', 'ム'), (r'me', 'メ'), (r'mo', 'モ'), (r'm', 'ム'),
        (r'ya', 'ヤ'), (r'yu', 'ユ'), (r'yo', 'ヨ'), (r'y', 'イ'),
        (r'ra|la', 'ラ'), (r'ri|li', 'リ'), (r'ru|lu', 'ル'), (r're|le', 'レ'), (r'ro|lo', 'ロ'), (r'r|l', 'ル'),
        (r'wa', 'ワ'), (r'wi', 'ウィ'), (r'we', 'ウェ'), (r'wo', 'ウォ'), (r'w', ''),
        (r'a', 'ア'), (r'i', 'イ'), (r'u', 'ウ'), (r'e', 'エ'), (r'o', 'オ')
    ]
    res = w
    for pat, rep in rules:
        res = re.sub(pat, rep, res)
    return re.sub(r'ー+', 'ー', res)

import bisect as _bisect_udi
import hashlib as _hashlib_udi
import pickle as _pickle_udi
import re as _re_udi

_ASCII_WORD_RE = _re_udi.compile(r"^[a-z0-9_\-\s]+$")
_NOISE_HEAD_RE = _re_udi.compile(r"^(?:の|な|に|を|が|は|で|と|も|へ|から|まで|音|声|響き|効果音|環境音|ノイズ|サウンド)+$")

def _katakana_to_hiragana_udi(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if 0x30A1 <= ord(c) <= 0x30F6 else c for c in text)

def _expand_romaji_variants(nr: str) -> list:
    if not nr or not nr.isascii():
        return [nr] if nr else []
    s = nr.lower().replace("'", "").replace("-", "")
    variants, seen = [], set()
    def add(v):
        if v and v not in seen:
            seen.add(v); variants.append(v)
    to_hep = (
        s.replace("sy", "sh").replace("ty", "ch").replace("zy", "j").replace("jy", "j")
        .replace("si", "shi").replace("ti", "chi").replace("tu", "tsu")
        .replace("hu", "fu").replace("zi", "ji").replace("di", "ji").replace("du", "zu")
        .replace("nn", "n")
    )
    to_hep = re.sub(r"m([bmp])", r"n\1", to_hep)
    to_kun = (
        to_hep.replace("sha", "sya").replace("shu", "syu").replace("sho", "syo")
        .replace("cha", "tya").replace("chu", "tyu").replace("cho", "tyo")
        .replace("ja", "zya").replace("ju", "zyu").replace("jo", "zyo")
        .replace("shi", "si").replace("chi", "ti").replace("tsu", "tu")
        .replace("fu", "hu").replace("ji", "zi")
    )
    base_forms = [s, to_hep, to_kun]
    for b in list(base_forms):
        sv = b.replace("ou", "o").replace("oo", "o").replace("oh", "o").replace("uu", "u").replace("aa", "a").replace("ii", "i").replace("ee", "e")
        base_forms.append(sv)
        if "o" in sv: base_forms.extend([sv.replace("o", "ou"), sv.replace("o", "oo")])
        if "u" in sv: base_forms.append(sv.replace("u", "uu"))
    for v in base_forms:
        add(v); add(v.replace("n", "nn"))
    return variants[:12]


class UnifiedDictIndex:
    def __init__(self, cache_path: str = "dict_index_cache.pkl"):
        self.cache_path = Path(cache_path)
        self.ja_to_en, self.en_to_ja, self.en_synonyms = {}, {}, {}
        self.core_ja_to_en, self.romaji_to_ja, self.kana_to_ja = {}, {}, {}
        self._sorted_romaji_keys, self._sorted_kana_keys = [], []
        self._sorted_ja_keys, self._sorted_en_keys = [], []
        self._signature = ""

    @staticmethod
    def _compute_signature(base_dict: dict, user_custom: dict) -> str:
        h = _hashlib_udi.sha256()
        for label, d in (("base", base_dict), ("user", user_custom)):
            if not isinstance(d, dict):
                continue
            ja, en, syn = d.get("ja_to_en") or {}, d.get("en_to_ja") or {}, d.get("en_synonyms") or {}
            h.update(f"{label}:{len(ja)}:{len(en)}:{len(syn)}".encode("utf-8"))
            for k in list(ja.keys())[:30] + list(ja.keys())[-30:] + list(en.keys())[:30] + list(en.keys())[-30:]:
                h.update(str(k).encode("utf-8", errors="ignore"))
        return h.hexdigest()[:24]

    def build(self, base_dict: dict, user_custom: dict, force: bool = False) -> None:
        sig = self._compute_signature(base_dict, user_custom)
        if not force and sig == self._signature and self.ja_to_en:
            return
        if not force and self.cache_path.exists():
            try:
                payload = _pickle_udi.loads(self.cache_path.read_bytes())
                if payload.get("sig") == sig:
                    self.__dict__.update(payload["data"])
                    self._signature = sig
                    return
            except Exception:
                pass
        ja_to_en, en_to_ja, en_synonyms = {}, {}, {}
        def _add_u(m, k, vs):
            if not k: return
            lst = m.setdefault(k, [])
            seen = set(lst)
            for v in vs:
                if v and v not in seen:
                    lst.append(v); seen.add(v)
        def _expand_en_tokens(en_list):
            out = []
            for e in en_list:
                el = e.strip().lower()
                if not el: continue
                out.append(el)
                if " " in el:
                    for tok in _re_udi.split(r"[\s\-_]+", el):
                        if len(tok) >= 3 and tok.isalpha() and tok not in ("the", "and", "for", "with", "from", "into", "sound", "sfx", "pack", "bag"):
                            out.append(tok)
            return out
        for src in (base_dict, user_custom):
            if not isinstance(src, dict): continue
            for k, vs in (src.get("ja_to_en") or {}).items():
                jk = str(k).strip()
                evs = [str(v).strip().lower() for v in (vs or []) if str(v).strip()]
                _add_u(ja_to_en, jk, evs)
                for ew in evs:
                    _add_u(en_to_ja, ew, [jk])
            for k, vs in (src.get("nuances") or {}).items():
                jk = str(k).strip()
                if isinstance(vs, list):
                    evs = [str(v).strip().lower() for v in vs if str(v).strip()]
                    _add_u(ja_to_en, jk, evs)
                    for ew in evs:
                        _add_u(en_to_ja, ew, [jk])
            for k, vs in (src.get("en_to_ja") or {}).items():
                nk = str(k).strip().lower()
                cvs = [str(v).strip() for v in (vs or []) if str(v).strip()]
                _add_u(en_to_ja, nk, cvs)
                for jw in cvs: _add_u(ja_to_en, jw, [nk])
            for k, vs in (src.get("en_synonyms") or {}).items():
                _add_u(en_synonyms, str(k).strip().lower(), [str(v).strip().lower() for v in (vs or []) if str(v).strip()])
        import pykakasi as _pk_udi
        kks = _pk_udi.kakasi()
        core_ja, romaji_ja, kana_ja = {}, {}, {}
        _STOP_KANJI = set("の音声明響中内外上下大小新旧的化性用系風感状製袋箱器機具材物体者人所場点面線")
        def _reg(jw, rom, hir):
            rc = _re_udi.sub(r"[^a-z0-9]", "", rom.lower())
            hc = _katakana_to_hiragana_udi(hir.strip())
            if rc: _add_u(romaji_ja, rc, [jw])
            if hc: _add_u(kana_ja, hc, [jw])
        # 接頭辞「お」「ご」付き日本語名詞の語幹双方向補完（例: お金 <-> 金, お茶 <-> 茶, お湯 <-> 湯）
        for jw in list(ja_to_en.keys()):
            if len(jw) >= 2 and jw[0] in ("お", "ご"):
                stem = jw[1:]
                if any(0x4E00 <= ord(c) <= 0x9FFF for c in stem):
                    if stem in ja_to_en:
                        _add_u(ja_to_en, jw, ja_to_en[stem][:8])
                    if jw in ja_to_en:
                        _add_u(ja_to_en, stem, ja_to_en[jw][:8])

        for jw, ens in list(ja_to_en.items()):
            try: toks = kks.convert(jw)
            except Exception: toks = []
            _reg(jw, "".join(t.get("hepburn", "") for t in toks), "".join(t.get("hira", "") for t in toks))
            expanded_ens = _expand_en_tokens(ens[:8])
            if len(toks) >= 2:
                for tok in toks:
                    orig = tok.get("orig", "").strip()
                    if not orig or len(orig) > 8 or _NOISE_HEAD_RE.match(orig): continue
                    if any(0x4E00 <= ord(c) <= 0x9FFF for c in orig) or len(orig) >= 2:
                        _add_u(core_ja, orig, expanded_ens[:8])
                        _reg(orig, tok.get("hepburn", ""), tok.get("hira", ""))
            if len(jw) >= 2:
                for ch in (jw[0], jw[-1]):
                    if (0x4E00 <= ord(ch) <= 0x9FFF) and ch not in _STOP_KANJI:
                        _add_u(core_ja, ch, expanded_ens[:6])
                        try:
                            ht = kks.convert(ch)
                            _reg(ch, "".join(t.get("hepburn", "") for t in ht), "".join(t.get("hira", "") for t in ht))
                        except Exception:
                            pass
        for cw, ens in core_ja.items():
            if cw not in ja_to_en: _add_u(ja_to_en, cw, ens)
            else: _add_u(ja_to_en, cw, ens)
            for ew in ens: _add_u(en_to_ja, ew, [cw])
        self.ja_to_en, self.en_to_ja, self.en_synonyms = ja_to_en, en_to_ja, en_synonyms
        self.core_ja_to_en, self.romaji_to_ja, self.kana_to_ja = core_ja, romaji_ja, kana_ja
        self._sorted_romaji_keys, self._sorted_kana_keys = sorted(romaji_ja), sorted(kana_ja)
        self._sorted_ja_keys, self._sorted_en_keys = sorted(ja_to_en), sorted(set(en_to_ja) | set(en_synonyms))
        self._signature = sig
        try:
            data = {k: getattr(self, k) for k in ("ja_to_en","en_to_ja","en_synonyms","core_ja_to_en","romaji_to_ja","kana_to_ja","_sorted_romaji_keys","_sorted_kana_keys","_sorted_ja_keys","_sorted_en_keys")}
            self.cache_path.write_bytes(_pickle_udi.dumps({"sig": sig, "data": data}, protocol=_pickle_udi.HIGHEST_PROTOCOL))
        except Exception: pass

    @staticmethod
    def _prefix_slice(keys, p, limit=60):
        if not p or not keys: return []
        i = _bisect_udi.bisect_left(keys, p)
        out = []
        while i < len(keys) and len(out) < limit and keys[i].startswith(p):
            out.append(keys[i]); i += 1
        return out

    def query(self, raw_text: str) -> dict:
        q = (raw_text or "").strip(); ql = q.lower()
        is_asc = bool(_ASCII_WORD_RE.match(ql))
        nk = _katakana_to_hiragana_udi(q) if not is_asc else ""
        nr = _re_udi.sub(r"[^a-z0-9]", "", ql) if is_asc else ""
        ex_j, ex_e, tr_e, tr_j, pr_j, pr_e, sy_e = [], [], [], [], [], [], []
        sj, se = set(), set()
        def aj(d, items):
            for w in items:
                if w and w not in sj: d.append(w); sj.add(w)
        def ae(d, items):
            for w in items:
                wl = w.lower()
                if wl and wl not in se: d.append(wl); se.add(wl)
        if is_asc:
            if ql in self.en_to_ja or ql in self.en_synonyms:
                ae(ex_e, [ql])
                if ql in self.en_to_ja: aj(tr_j, self.en_to_ja[ql][:15])
                if ql in self.en_synonyms: ae(sy_e, self.en_synonyms[ql][:12])
            _nr_vars = _expand_romaji_variants(nr) if nr else []
            for _nv in _nr_vars:
                if _nv in self.romaji_to_ja:
                    jh = self.romaji_to_ja[_nv]; aj(ex_j, jh)
                    for jw in jh[:12]: ae(tr_e, self.ja_to_en.get(jw, [])[:25] + self.core_ja_to_en.get(jw, [])[:6])
            if len(ql) >= 2:
                ep = self._prefix_slice(self._sorted_en_keys, ql, 50); ae(pr_e, ep)
                for w in ep[:8]: aj(tr_j, self.en_to_ja.get(w, [])[:4])
            if len(nr) >= 2:
                for _nv in _nr_vars[:4]:
                    if len(_nv) >= 2:
                        for rp in self._prefix_slice(self._sorted_romaji_keys, _nv, 40):
                            jp = self.romaji_to_ja.get(rp, []); aj(pr_j, jp[:4])
                            for jw in jp[:3]: ae(tr_e, self.ja_to_en.get(jw, [])[:4])
        else:
            for f in (q, nk):
                if not f: continue
                if f in self.ja_to_en: aj(ex_j, [f]); ae(tr_e, self.ja_to_en[f][:45])
                if f in self.core_ja_to_en: aj(ex_j, [f]); ae(tr_e, self.core_ja_to_en[f][:30])
                if f in self.kana_to_ja:
                    kh = self.kana_to_ja[f]; aj(ex_j, kh[:12])
                    for jw in kh[:10]: ae(tr_e, self.ja_to_en.get(jw, [])[:25])
            if len(q) >= 1:
                jp = self._prefix_slice(self._sorted_ja_keys, q, 40); aj(pr_j, jp)
                for jw in jp[:6]: ae(tr_e, self.ja_to_en.get(jw, [])[:4])
            if len(nk) >= 2:
                for kp in self._prefix_slice(self._sorted_kana_keys, nk, 30):
                    jws = self.kana_to_ja.get(kp, []); aj(pr_j, jws[:3])
                    for jw in jws[:2]: ae(tr_e, self.ja_to_en.get(jw, [])[:3])
        for ew in list(ex_e + tr_e)[:6]: ae(sy_e, self.en_synonyms.get(ew, [])[:5])
        return {"is_ascii": is_asc, "exact_ja": ex_j, "exact_en": ex_e, "translated_en": tr_e, "translated_ja": tr_j, "prefix_ja": pr_j, "prefix_en": pr_e, "synonyms_en": sy_e}

def singularize_en_candidates(word: str) -> list[str]:
    w = (word or "").strip().lower()
    if len(w) < 4 or not w.isalpha():
        return []
    out = []
    if w.endswith("ies") and len(w) >= 5:
        out.append(w[:-3] + "y")
    elif w.endswith("ves") and len(w) >= 5:
        out.append(w[:-3] + "f")
        out.append(w[:-3] + "fe")
    elif w.endswith(("ches", "shes", "sses", "xes", "zes")) and len(w) >= 5:
        out.append(w[:-2])
    elif w.endswith("s") and not w.endswith(("ss", "us", "is", "as", "os")):
        out.append(w[:-1])
    return out

