"""사용자 데이터 폴더의 캐시 정리, 종료 시 썸네일 초기화, 안전한 백업 기반 초기화를 제공합니다."""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .core import connect_db
from .data_location import INCOMPLETE, LOCK

RESET_BACKUP_PREFIX = '.reset-backup-'
# disk_browser._cache_target()이 생성하는 SHA256(64 hex) + .png 캐시 파일만 식별합니다.
FOLDER_THUMB_RE = re.compile(r'^[0-9a-f]{64}\.png$')

# BMK AI Studio가 사용자 데이터 폴더 안에서 직접 생성·관리하는 항목 화이트리스트
MANAGED_RESET_ALWAYS = {
    'library.sqlite3',
    'library.sqlite3-wal',
    'library.sqlite3-shm',
    'library.sqlite3-journal',
    'sessions.sqlite3',
    'sessions.sqlite3-wal',
    'sessions.sqlite3-shm',
    'sessions.sqlite3-journal',
    'sessions',
    'recovery',
    'folder-thumbnails',
    'clipboard',
    'crop_sources',
    'masks',
    'note-sync-backups',
    'note_sync_cache.json',
    'vlm-secrets.private.json',
}
MANAGED_RESET_OPTIONAL = {
    'exports': 'keep_exports',
    'models': 'keep_models',
    'wildcards': 'keep_wildcards',
}


class ResetRollbackError(RuntimeError):
    """초기화 중간 실패 후 기존 위치로의 롤백까지 일부 실패했을 때 발생합니다."""

    def __init__(self, backup_dir: Path, failed_restore: list[str], cause: Exception):
        self.backup_dir = Path(backup_dir)
        self.failed_restore = list(failed_restore)
        self.cause = cause
        names = ', '.join(self.failed_restore)
        super().__init__(
            f'초기화 중 오류가 발생했고 일부 항목을 원래 위치로 되돌리지 못했습니다: {names}\n'
            f'백업 폴더에서 데이터를 확인하세요: {self.backup_dir}\n원인: {cause}'
        )


def _norm_name(name: str) -> str:
    return name.casefold() if os.name == 'nt' else name


def is_reset_backup_name(name: str) -> bool:
    return isinstance(name, str) and _norm_name(name).startswith(_norm_name(RESET_BACKUP_PREFIX))


def is_folder_thumbnail_name(name: str) -> bool:
    return isinstance(name, str) and bool(FOLDER_THUMB_RE.match(name))


def format_bytes(size: int) -> str:
    value = float(max(0, int(size)))
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024.0 or unit == 'GB':
            return f'{int(value)} B' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024.0
    return f'{value:.1f} GB'


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, 'is_junction', None)
        if callable(is_junction) and is_junction():
            return True
    except OSError:
        return True
    return False


def _folder_thumbnail_stats(root: Path) -> tuple[int, int]:
    folder = Path(root) / 'folder-thumbnails'
    if not folder.exists() or not folder.is_dir() or _is_link_or_junction(folder):
        return 0, 0
    count = 0
    total = 0
    try:
        with os.scandir(folder) as scan:
            for entry in scan:
                if not is_folder_thumbnail_name(entry.name):
                    continue
                try:
                    if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                        continue
                    total += entry.stat(follow_symlinks=False).st_size
                    count += 1
                except OSError:
                    continue
    except OSError:
        return 0, 0
    return count, total


def estimate_cache_bytes(root) -> dict:
    """현재 사용자 데이터 폴더의 썸네일·파생 캐시 사용량을 집계합니다(읽기 전용)."""
    root_path = Path(root).resolve()
    folder_files, folder_bytes = _folder_thumbnail_stats(root_path)
    large_rows = large_bytes = 0
    small_rows = small_bytes = 0
    visual_rows = 0
    semantic_rows = semantic_bytes = 0
    db_path = root_path / 'library.sqlite3'
    if db_path.is_file():
        with closing(connect_db(db_path, wal=False)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'large_thumbnails' in tables:
                large_rows, large_bytes = db.execute(
                    'SELECT count(*), coalesce(sum(length(thumbnail)), 0) FROM large_thumbnails'
                ).fetchone()
            if 'image_index' in tables:
                small_rows, small_bytes = db.execute(
                    'SELECT count(*), coalesce(sum(length(thumbnail)), 0) '
                    'FROM image_index WHERE thumbnail IS NOT NULL AND length(thumbnail) > 0'
                ).fetchone()
            if 'visual_signatures' in tables:
                visual_rows = db.execute('SELECT count(*) FROM visual_signatures').fetchone()[0]
            if 'semantic_vectors' in tables:
                semantic_rows, semantic_bytes = db.execute(
                    'SELECT count(*), coalesce(sum(length(vector)), 0) FROM semantic_vectors'
                ).fetchone()
    total_bytes = folder_bytes + large_bytes + small_bytes + semantic_bytes
    return {
        'folder_files': int(folder_files),
        'folder_bytes': int(folder_bytes),
        'large_rows': int(large_rows),
        'large_bytes': int(large_bytes),
        'small_rows': int(small_rows),
        'small_bytes': int(small_bytes),
        'visual_rows': int(visual_rows),
        'semantic_rows': int(semantic_rows),
        'semantic_bytes': int(semantic_bytes),
        'total_bytes': int(total_bytes),
    }


def clear_thumbnails(root, *, include_small: bool = True, vacuum: bool = True) -> dict:
    """탐색 썸네일 폴더(SHA256 캐시 파일)와 DB 썸네일(512px 및 선택적 160px)을 비우고 필요 시 DB를 압축합니다.

    호출 전 관련 백그라운드 썸네일/색인 작업과 열린 메인 DB 연결이 정리되어 있어야 합니다.
    """
    root_path = Path(root).resolve()
    folder_files = 0
    folder_bytes = 0
    folder = root_path / 'folder-thumbnails'
    if folder.exists() and folder.is_dir() and not _is_link_or_junction(folder):
        try:
            with os.scandir(folder) as scan:
                targets = []
                for entry in scan:
                    if not is_folder_thumbnail_name(entry.name):
                        continue
                    try:
                        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                            continue
                        targets.append((entry.path, entry.stat(follow_symlinks=False).st_size))
                    except OSError:
                        continue
            for file_path, size in targets:
                try:
                    os.unlink(file_path)
                    folder_files += 1
                    folder_bytes += size
                except OSError:
                    continue
        except OSError:
            pass

    large_rows = large_bytes = 0
    small_rows = small_bytes = 0
    vacuumed = False
    db_path = root_path / 'library.sqlite3'
    if db_path.is_file():
        with closing(connect_db(db_path, wal=False)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            with db:
                if 'large_thumbnails' in tables:
                    large_rows, large_bytes = db.execute(
                        'SELECT count(*), coalesce(sum(length(thumbnail)), 0) FROM large_thumbnails'
                    ).fetchone()
                    if large_rows:
                        db.execute('DELETE FROM large_thumbnails')
                if include_small and 'image_index' in tables:
                    small_rows, small_bytes = db.execute(
                        'SELECT count(*), coalesce(sum(length(thumbnail)), 0) '
                        'FROM image_index WHERE thumbnail IS NOT NULL AND length(thumbnail) > 0'
                    ).fetchone()
                    if small_rows:
                        db.execute(
                            "UPDATE image_index SET thumbnail = X'' "
                            'WHERE thumbnail IS NOT NULL AND length(thumbnail) > 0'
                        )
            db_cleared = int(large_bytes) + int(small_bytes)
            if vacuum and db_cleared > 0:
                try:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except sqlite3.DatabaseError:
                    pass
                db.execute('VACUUM')
                try:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except sqlite3.DatabaseError:
                    pass
                vacuumed = True

    return {
        'folder_files': int(folder_files),
        'folder_bytes': int(folder_bytes),
        'large_rows': int(large_rows),
        'large_bytes': int(large_bytes),
        'small_rows': int(small_rows),
        'small_bytes': int(small_bytes),
        'total_bytes': int(folder_bytes + large_bytes + small_bytes),
        'vacuumed': vacuumed,
    }


def cleanup_cache_and_temp(root) -> dict:
    """파생 캐시(모든 썸네일·유사/의미 캐시)를 비우고 DB를 압축합니다. 노트·설정·라이브러리는 유지합니다."""
    root_path = Path(root).resolve()
    summary = clear_thumbnails(root_path, include_small=True, vacuum=False)
    visual_rows = 0
    semantic_rows = semantic_bytes = 0
    vacuumed = False
    db_path = root_path / 'library.sqlite3'
    if db_path.is_file():
        with closing(connect_db(db_path, wal=False)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            with db:
                if 'visual_signatures' in tables:
                    visual_rows = db.execute('SELECT count(*) FROM visual_signatures').fetchone()[0]
                    if visual_rows:
                        db.execute('DELETE FROM visual_signatures')
                if 'semantic_vectors' in tables:
                    semantic_rows, semantic_bytes = db.execute(
                        'SELECT count(*), coalesce(sum(length(vector)), 0) FROM semantic_vectors'
                    ).fetchone()
                    if semantic_rows:
                        db.execute('DELETE FROM semantic_vectors')
            freelist = db.execute('PRAGMA freelist_count').fetchone()[0]
            if summary['large_bytes'] + summary['small_bytes'] + semantic_bytes > 0 or visual_rows > 0 or freelist > 0:
                try:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except sqlite3.DatabaseError:
                    pass
                db.execute('VACUUM')
                try:
                    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                except sqlite3.DatabaseError:
                    pass
                vacuumed = True

    summary.update(
        visual_rows=int(visual_rows),
        semantic_rows=int(semantic_rows),
        semantic_bytes=int(semantic_bytes),
        total_bytes=int(summary['total_bytes'] + semantic_bytes),
        vacuumed=vacuumed,
    )
    return summary


def _checkpoint_sqlite_if_exists(db_path: Path):
    if not db_path.is_file() or _is_link_or_junction(db_path):
        return
    try:
        with closing(sqlite3.connect(db_path)) as db:
            db.execute('PRAGMA busy_timeout = 5000')
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    except sqlite3.DatabaseError:
        pass


def reset_user_data(
    root,
    *,
    keep_exports: bool = True,
    keep_models: bool = True,
    keep_wildcards: bool = True,
) -> dict:
    """BMK 관리 데이터만 영구 삭제 없이 `.reset-backup-<시각>` 폴더로 안전 이동해 초기화합니다.

    - `--user-directory` 안에 섞여 있는 사용자 원본 이미지·무관한 하위 폴더는 절대 이동하지 않습니다.
    - 같은 볼륨 내 `os.rename`을 사용하며, 중간 실패 시 이미 이동한 항목을 역순 롤백합니다.
    - 호출 전 모든 백그라운드 작업·타이머·메인 DB 연결을 닫아야 합니다(`.bmk-studio.lock`은 유지).
    """
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError('사용자 데이터 폴더를 찾을 수 없습니다: ' + str(root_path))

    # WAL 내용을 본체 DB에 병합해 백업본의 SQLite 무결성을 확보합니다.
    for rel in ('library.sqlite3', 'sessions.sqlite3', Path('recovery') / 'sessions.sqlite3'):
        _checkpoint_sqlite_if_exists(root_path / rel)

    optional_flags = {
        'keep_exports': keep_exports,
        'keep_models': keep_models,
        'keep_wildcards': keep_wildcards,
    }
    target_names = {_norm_name(name) for name in MANAGED_RESET_ALWAYS}
    for folder_name, flag_name in MANAGED_RESET_OPTIONAL.items():
        if not optional_flags[flag_name]:
            target_names.add(_norm_name(folder_name))
    reserved = {_norm_name(LOCK), _norm_name(INCOMPLETE)}

    entries = []
    kept = []
    for entry in sorted(root_path.iterdir(), key=lambda p: p.name.casefold()):
        norm = _norm_name(entry.name)
        if norm in reserved or is_reset_backup_name(entry.name) or norm not in target_names:
            kept.append(entry.name)
            continue
        if _is_link_or_junction(entry):
            kept.append(entry.name)
            continue
        entries.append(entry)

    if not entries:
        return {'backup_dir': None, 'moved': [], 'kept': kept}

    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup_dir = root_path / f'{RESET_BACKUP_PREFIX}{stamp}'
    suffix = 1
    while backup_dir.exists():
        backup_dir = root_path / f'{RESET_BACKUP_PREFIX}{stamp}-{suffix}'
        suffix += 1
    backup_dir.mkdir(exist_ok=False)

    moved_pairs: list[tuple[Path, Path]] = []
    try:
        for entry in entries:
            dest = backup_dir / entry.name
            os.rename(entry, dest)
            moved_pairs.append((entry, dest))
    except Exception as exc:
        failed_restore: list[str] = []
        for orig, dest in reversed(moved_pairs):
            try:
                os.rename(dest, orig)
            except OSError:
                failed_restore.append(orig.name)
        if not failed_restore:
            try:
                backup_dir.rmdir()
            except OSError:
                pass
            raise
        raise ResetRollbackError(backup_dir, failed_restore, exc) from exc

    return {'backup_dir': str(backup_dir), 'moved': [orig.name for orig, _ in moved_pairs], 'kept': kept}
