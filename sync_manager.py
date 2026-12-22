import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import os, sys
HOST_STORAGE_DIR = Path("/Users/Shared/iKonLab_Word_Picks") if sys.platform == "darwin" else Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "iKonLab_Word_Picks"


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_or_create_owner_id(storage_dir: Path) -> str:
    owner_file = storage_dir / "sync_owner.json"
    info = _read_json(owner_file, {})
    oid = str(info.get("owner_id") or "").strip()
    if not oid:
        host_info = _read_json(HOST_STORAGE_DIR / "sync_owner.json", {})
        oid = str(host_info.get("owner_id") or "").strip() or f"ikonlab_{uuid.uuid4().hex[:16]}"
        _write_json(owner_file, {"owner_id": oid, "updated_at": time.time()})
    return oid


def _db_signature(storage_dir: Path) -> Tuple[set, set]:
    cat = _read_json(storage_dir / "databases/_catalog.json", {})
    names, sigs = set(), set()
    if isinstance(cat, dict):
        for meta in cat.values():
            if isinstance(meta, dict):
                nm = str(meta.get("name") or "").strip()
                cnt = int(meta.get("count") or 0)
                if nm:
                    names.add(nm)
                if nm and cnt > 0:
                    sigs.add((nm, cnt))
    return names, sigs


def is_compatible_storage(dir_a: Path, dir_b: Path) -> bool:
    if dir_a.resolve() == dir_b.resolve():
        return False
    oid_a = str(_read_json(dir_a / "sync_owner.json", {}).get("owner_id") or "").strip()
    oid_b = str(_read_json(dir_b / "sync_owner.json", {}).get("owner_id") or "").strip()
    if oid_a and oid_b:
        return oid_a == oid_b
    names_a, sigs_a = _db_signature(dir_a)
    names_b, sigs_b = _db_signature(dir_b)
    if not names_a or not names_b:
        return True
    if sigs_a & sigs_b or len(names_a & names_b) >= 2:
        return True
    keys_a = set((_read_json(dir_a / "user_custom.json", {}).get("adopt_scores") or {}).keys())
    keys_b = set((_read_json(dir_b / "user_custom.json", {}).get("adopt_scores") or {}).keys())
    return bool(keys_a and keys_b and len(keys_a & keys_b) >= max(3, int(min(len(keys_a), len(keys_b)) * 0.3)))


def _merge_user_custom(uc_a: dict, uc_b: dict) -> dict:
    j2e: Dict[str, List[str]] = {}
    for src in (uc_a.get("ja_to_en") or {}, uc_b.get("ja_to_en") or {}):
        if isinstance(src, dict):
            for k, vals in src.items():
                cur = j2e.setdefault(k, [])
                for v in (vals if isinstance(vals, list) else [vals]):
                    if v and v not in cur:
                        cur.append(v)
    scores: Dict[str, float] = {}
    for src in (uc_a.get("adopt_scores") or {}, uc_b.get("adopt_scores") or {}):
        if isinstance(src, dict):
            for k, v in src.items():
                try:
                    fv = float(v)
                    if k not in scores or fv > scores[k]:
                        scores[k] = int(fv) if fv.is_integer() else fv
                except Exception:
                    pass
    favs = list(dict.fromkeys([x for x in (uc_a.get("favorites") or []) + (uc_b.get("favorites") or []) if x]))
    hist = list(dict.fromkeys([x for x in (uc_a.get("recent_history") or []) + (uc_b.get("recent_history") or []) if x]))[:120]
    return {"ja_to_en": j2e, "adopt_scores": scores, "favorites": favs, "recent_history": hist}


def _backup_before_sync(target_dir: Path):
    try:
        if not target_dir.exists():
            return
        b_root = target_dir / "backups"
        b_root.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        dst = b_root / ts
        dst.mkdir(parents=True, exist_ok=True)
        for fn in ("user_custom.json", "shared_dict.json", "favorites.json", "history.json", "sync_owner.json"):
            src = target_dir / fn
            if src.exists():
                shutil.copy2(src, dst / fn)
        cat_src = target_dir / "databases" / "_catalog.json"
        if cat_src.exists():
            (dst / "databases").mkdir(parents=True, exist_ok=True)
            shutil.copy2(cat_src, dst / "databases" / "_catalog.json")
        existing = sorted([d for d in b_root.iterdir() if d.is_dir()])
        for old_d in existing[:-5]:
            shutil.rmtree(old_d, ignore_errors=True)
    except Exception:
        pass


def _db_file_candidates(db_dir: Path, db_id: str) -> List[Path]:
    cands = [db_dir / f"{db_id}.json", db_dir / f"{db_id}.pkl"]
    if db_id == "default":
        cands.extend([db_dir / "sfx_index.json", db_dir / "sfx_index.pkl"])
    return [p for p in cands if p.exists()]


def sync_pair_dirs(dir_a: Path, dir_b: Path, force: bool = False) -> Tuple[bool, str]:
    if not dir_a.exists() or not dir_b.exists():
        return False, "対象フォルダが存在しません"
    if not force and not is_compatible_storage(dir_a, dir_b):
        return False, f"別構成のデータベースのため同期をスキップしました: {dir_b}"
    oid = get_or_create_owner_id(dir_a)
    _write_json(dir_a / "sync_owner.json", {"owner_id": oid, "updated_at": time.time()})
    _write_json(dir_b / "sync_owner.json", {"owner_id": oid, "updated_at": time.time()})
    _backup_before_sync(dir_a)
    _backup_before_sync(dir_b)

    empty_uc = {"ja_to_en": {}, "adopt_scores": {}, "favorites": [], "recent_history": []}
    merged_uc = _merge_user_custom(_read_json(dir_a / "user_custom.json", empty_uc), _read_json(dir_b / "user_custom.json", empty_uc))
    _write_json(dir_a / "user_custom.json", merged_uc)
    _write_json(dir_b / "user_custom.json", merged_uc)

    db_dir_a, db_dir_b = dir_a / "databases", dir_b / "databases"
    db_dir_a.mkdir(parents=True, exist_ok=True)
    db_dir_b.mkdir(parents=True, exist_ok=True)
    cat_a = _read_json(db_dir_a / "_catalog.json", {})
    cat_b = _read_json(db_dir_b / "_catalog.json", {})
    if not isinstance(cat_a, dict): cat_a = {}
    if not isinstance(cat_b, dict): cat_b = {}

    merged_cat = {}
    for db_id in set(cat_a.keys()) | set(cat_b.keys()):
        ma = cat_a.get(db_id) if isinstance(cat_a.get(db_id), dict) else None
        mb = cat_b.get(db_id) if isinstance(cat_b.get(db_id), dict) else None
        if ma and not mb:
            merged_cat[db_id] = dict(ma)
            for f in _db_file_candidates(db_dir_a, db_id): shutil.copy2(f, db_dir_b / f.name)
        elif mb and not ma:
            merged_cat[db_id] = dict(mb)
            for f in _db_file_candidates(db_dir_b, db_id): shutil.copy2(f, db_dir_a / f.name)
        elif ma and mb:
            sz_a = max((f.stat().st_size for f in _db_file_candidates(db_dir_a, db_id)), default=0)
            sz_b = max((f.stat().st_size for f in _db_file_candidates(db_dir_b, db_id)), default=0)
            cnt_a = int(ma.get("count") or 0)
            cnt_b = int(mb.get("count") or 0)
            if sz_a > 10240 and sz_b <= 10240:
                use_b = False
            elif sz_b > 10240 and sz_a <= 10240:
                use_b = True
            elif cnt_a > 0 and cnt_b == 0:
                use_b = False
            elif cnt_b > 0 and cnt_a == 0:
                use_b = True
            else:
                use_b = float(mb.get("mtime") or 0.0) > float(ma.get("mtime") or 0.0)
            if use_b:
                merged_cat[db_id] = dict(mb)
                for f in _db_file_candidates(db_dir_b, db_id): shutil.copy2(f, db_dir_a / f.name)
                if sz_b > 10240 and (db_dir_a / f"{db_id}.pkl").exists() and (db_dir_a / f"{db_id}.pkl").stat().st_size <= 10240:
                    (db_dir_a / f"{db_id}.pkl").unlink()
            else:
                merged_cat[db_id] = dict(ma)
                for f in _db_file_candidates(db_dir_a, db_id): shutil.copy2(f, db_dir_b / f.name)
                if sz_a > 10240 and (db_dir_b / f"{db_id}.pkl").exists() and (db_dir_b / f"{db_id}.pkl").stat().st_size <= 10240:
                    (db_dir_b / f"{db_id}.pkl").unlink()
    if merged_cat:
        _write_json(db_dir_a / "_catalog.json", merged_cat)
        _write_json(db_dir_b / "_catalog.json", merged_cat)
    return True, f"双方向同期完了 (学習:{len(merged_uc['adopt_scores'])}語 / お気に入り:{len(merged_uc['favorites'])}件 / DB:{len(merged_cat)}件)"


KNOWN_PATHS_FILE = HOST_STORAGE_DIR / "sync_known_paths.json"

def remember_portable_dir(storage_dir: Path) -> None:
    try:
        res = storage_dir.resolve()
        if str(res).startswith("/Volumes/") and res.is_dir():
            items = _read_json(KNOWN_PATHS_FILE, [])
            if not isinstance(items, list):
                items = []
            s_res = str(res)
            if s_res not in items:
                items.append(s_res)
                _write_json(KNOWN_PATHS_FILE, items)
    except Exception:
        pass

def find_connected_portable_dirs() -> List[Path]:
    found: List[Path] = []
    seen = set()
    def _add(p: Path):
        try:
            rp = p.resolve()
            if rp.is_dir() and str(rp) not in seen:
                seen.add(str(rp))
                found.append(rp)
        except Exception:
            pass

    # 1. 過去に外付けSSD上で起動・同期した記憶済みパス（何階層深くても即発見）
    known = _read_json(KNOWN_PATHS_FILE, [])
    if isinstance(known, list):
        for raw in known:
            _add(Path(raw))

    # 2. 現在接続中の /Volumes 配下（直下〜2階層まで高速スキャン）
    vols = Path("/Volumes")
    if vols.exists():
        for v in vols.iterdir():
            try:
                if not v.is_dir() or v.name.startswith("."):
                    continue
                _add(v / "launcher_data")
                for sub1 in v.iterdir():
                    if sub1.is_dir() and not sub1.name.startswith(".") and not sub1.name.endswith(".app"):
                        _add(sub1 / "launcher_data")
                        for sub2 in sub1.iterdir():
                            if sub2.is_dir() and not sub2.name.startswith(".") and not sub2.name.endswith(".app"):
                                _add(sub2 / "launcher_data")
            except Exception:
                continue
    return found


def sync_all_connected_ssds(current_storage_dir: Path) -> List[str]:
    remember_portable_dir(current_storage_dir)
    logs: List[str] = []
    targets: List[Path] = []
    if HOST_STORAGE_DIR.exists() and HOST_STORAGE_DIR.resolve() != current_storage_dir.resolve():
        targets.append(HOST_STORAGE_DIR)
    for ld in find_connected_portable_dirs():
        if ld.resolve() != current_storage_dir.resolve() and ld not in targets:
            targets.append(ld)
    for t in targets:
        ok, msg = sync_pair_dirs(current_storage_dir, t)
        if ok: logs.append(f"{t.parent.name}: {msg}")
    if len(targets) >= 2:
        for t in targets: sync_pair_dirs(current_storage_dir, t)
    return logs


def has_uninitialized_portable_db(current_storage_dir: Path) -> bool:
    if current_storage_dir.resolve() == HOST_STORAGE_DIR.resolve() or not HOST_STORAGE_DIR.exists():
        return False
    return (not _read_json(current_storage_dir / "databases/_catalog.json", {})) and bool(_read_json(HOST_STORAGE_DIR / "databases/_catalog.json", {}))


def export_to_external_ssd(target_volume: Path, current_storage_dir: Path, app_bundle: Optional[Path] = None) -> str:
    if not target_volume.exists() or not target_volume.is_dir():
        raise FileNotFoundError(f"外付けSSDが見つかりません: {target_volume}")
    # ドライブのルート(/Volumes/SSD名)が直接選ばれた場合は、散らかり防止のため WordPicks フォルダを自動作成して格納
    if target_volume.parent == Path("/Volumes") and not (target_volume / "launcher_data").exists():
        target_volume = target_volume / "WordPicks"
        target_volume.mkdir(parents=True, exist_ok=True)
    copied_app = False
    if app_bundle and app_bundle.exists() and str(app_bundle).endswith(".app"):
        dst_app = target_volume / app_bundle.name
        if dst_app.resolve() != app_bundle.resolve():
            if dst_app.exists(): shutil.rmtree(dst_app)
            shutil.copytree(app_bundle, dst_app, symlinks=True)
            import subprocess, sys
            if sys.platform == "darwin":
                import plistlib
                _pl_p = dst_app / "Contents/Info.plist"
                if _pl_p.exists():
                    with open(_pl_p, "rb") as _f:
                        _pl = plistlib.load(_f)
                    _port_icns = dst_app / "Contents/Resources/WordPicks_Portable.icns"
                    _target_icon = "WordPicks_Portable.icns" if _port_icns.exists() else "WordPicks.icns"
                    if _pl.get("CFBundleIconFile") != _target_icon:
                        _pl["CFBundleIconFile"] = _target_icon
                        with open(_pl_p, "wb") as _f:
                            plistlib.dump(_pl, _f)
                subprocess.run(["dot_clean", "-m", str(dst_app)], capture_output=True)
                subprocess.run(["xattr", "-cr", str(dst_app)], capture_output=True)
                subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(dst_app)], capture_output=True)
            copied_app = True
    dst_data = target_volume / "launcher_data"
    dst_data.mkdir(parents=True, exist_ok=True)
    oid = get_or_create_owner_id(current_storage_dir)
    _write_json(dst_data / "sync_owner.json", {"owner_id": oid, "updated_at": time.time()})
    for fname in ("base_dict.json", "shared_dict.json", "dict_index_cache.pkl"):
        src_f = current_storage_dir / fname
        if src_f.exists(): shutil.copy2(src_f, dst_data / fname)
    ok, msg = sync_pair_dirs(current_storage_dir, dst_data)
    if not ok: raise RuntimeError(msg)
    app_note = f"・アプリ本体（{app_bundle.name}）をコピーしました\n" if copied_app else ""
    return f"{app_note}・データフォルダ（{dst_data}）へ引き継ぎ完了\n・{msg}"
