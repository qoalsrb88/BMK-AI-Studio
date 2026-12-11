"""Two-way sync between the app's notes and a ComfyUI BMK Tabbed Notes folder (bmk_notes).

The folder keeps one note per file, <category folders>/<title>.json; ComfyUI rebuilds .bmk_meta.json and the
.txt mirrors itself. Each linked note remembers its base (file bytes hash, app content hash, title and category
at the last sync). A side is changed only while it still matches that base, so edits on both sides become
conflicts instead of overwrites. Files are never deleted: they move to the folder's .trash like ComfyUI does.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path, PurePosixPath

from .core import (NOTE_IMPORT_CONFIRM, NOTE_IMPORT_LOCK, NOTE_IMPORT_MAX_BYTES, canonical_json, json_text,
                   large_non_note_reason, normalize_category, note_skip_reason, validate_note)

APP_FIELDS = ('schema', 'source', '_studio_category', '_studio_image_transfers')  # app-only keys never written to files
NODE_FIELDS = ('prompt', 'negative', 'notes', 'loras', 'ui', 'params')  # the only keys the node keeps when it saves
UNSORTED = '미분류'  # folder for notes without a category; ComfyUI shows only notes inside category folders
UNTITLED = '제목 없는 노트'
MAX_ABS_PATH = 240  # same limit as the ComfyUI node
MASS_MISSING = 20
SETTINGS_KEY = 'note_sync'  # {'folder', 'enabled'}: chosen in the settings dialog
BASE_KEY = 'note_sync_base'  # {'folder', 'dirs'}: folder the links belong to, folders this app created
STAMPS_KEY = 'note_sync_stamps'  # {'folder', 'files', 'skip'}: persisted (mtime_ns, size) -> hash / skip reason
_NOTES_CACHE = ('_notes',)
_SKIP_CACHE = ('_skip',)
_STAMPS_LOADED = ('_stamps_loaded',)
SYNC_LOCK = threading.Lock()
_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

KIND_REASONS = {
    'both': '앱과 폴더에서 모두 바뀜',
    'occupied': '같은 이름의 다른 노트 파일이 폴더에 있음',
    'deleted': '앱에서 고친 노트의 파일이 폴더에서 사라짐',
    'archived': '앱에서 보관했지만 폴더의 파일이 바뀜',
    'duplicate': '같은 파일 이름이 되는 노트가 앱에 여럿 있음 · 노트 이름을 바꾸면 동기화됩니다',
    'swap': '다른 노트와 파일 이름을 서로 바꾸는 중 · 한 노트를 다른 이름으로 먼저 바꾼 뒤 다시 바꾸세요',
}
RESOLVABLE = ('both', 'occupied', 'deleted', 'archived')


class NoteSyncError(Exception):
    pass


class Changed(Exception):
    """A file changed after planning; the action waits for the next sync."""


def safe_name(name, fallback=''):
    """File or folder name exactly like the ComfyUI node makes it."""
    name = _INVALID.sub('_', str(name or ''))
    name = name.strip().rstrip('. ').lstrip('.').strip()
    return name or fallback


def note_path(title, category):
    """Relative posix path of a note file."""
    folders = [safe_name(part, '_') for part in (category.split('/') if category else [UNSORTED])]
    return '/'.join(folders + [safe_name(title, UNTITLED) + '.json'])


def path_category(rel):
    category = '/'.join(PurePosixPath(rel).parts[:-1])
    return '' if category == UNSORTED else normalize_category(category)


def title_for(rel, current=None):
    """Title for a file; keeps the app's own spelling while it still maps to that file name."""
    stem = PurePosixPath(rel).stem
    return current if current is not None and safe_name(current, UNTITLED) == stem else stem


def category_for(rel, current=None):
    folder = PurePosixPath(rel).parent.as_posix()
    if current is not None and PurePosixPath(note_path('x', current)).parent.as_posix() == folder:
        return current
    return path_category(rel)


def file_doc(body):
    """The part of an app note written to the folder: everything except the app's own keys."""
    return {key: value for key, value in body.items() if key not in APP_FIELDS}


def doc_hash(doc):
    return hashlib.sha256(canonical_json(doc).encode('utf-8')).hexdigest()


def encode(doc):
    """File bytes in the node's own format: UTF-8, indent 1, LF, no final newline."""
    return json.dumps(doc, ensure_ascii=False, indent=1).encode('utf-8')


def merged_body(body, doc):
    """App body after taking a file's content. The node's own fields follow the file (a cleared LoRA list stays
    cleared); fields the node drops when it saves (app keys, unknown fields) keep the app's value unless the
    file has them."""
    return {**doc, **{key: value for key, value in body.items() if key not in NODE_FIELDS and key not in doc}}


def takes_nothing(body, doc):
    """Whether taking the file would leave the app note as it is."""
    return doc_hash(file_doc(merged_body(body, doc))) == doc_hash(file_doc(body))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def parse_note(data):
    """(file doc, None) for a BMK note file, (None, reason) for other JSON; raises for unreadable notes."""
    doc = json.loads(data.decode('utf-8-sig'))
    reason = note_skip_reason(doc)
    if reason:
        return None, reason
    validate_note(doc)
    return file_doc(doc), None


def folder_key(folder):
    return os.path.normcase(os.path.abspath(str(folder)))


def path_key(rel):
    return os.path.normcase(str(rel)).replace('\\', '/')


def _retry(fn, attempts=5):
    # Explorer, Dropbox or a virus scanner may briefly hold the file.
    for attempt in range(attempts):
        try:
            return fn()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))


class Entry:
    """A note file found in the folder; bytes are read only when its hash or content is needed."""

    def __init__(self, root, rel, stat, cache):
        self.root, self.rel, self.cache = root, rel, cache
        self.stamp = (stat.st_mtime_ns, stat.st_size)
        self.data = None
        cached = cache.get(rel)
        self.hash = cached[1] if cached and cached[0] == self.stamp else None

    def _path(self):
        return self.root / self.rel

    def read(self):
        if self.data is None:
            self.data = self._path().read_bytes()
            self.hash = digest(self.data)
            self.cache[self.rel] = (self.stamp, self.hash)
        return self.data

    def digest(self):
        if self.hash is None:
            if self.stamp[1] > NOTE_IMPORT_MAX_BYTES:
                with self._path().open('rb') as stream:
                    self.hash = hashlib.file_digest(stream, 'sha256').hexdigest()
                self.cache[self.rel] = (self.stamp, self.hash)
            else:
                self.read()
        return self.hash

    def note(self):
        skip_cache = self.cache.get(_SKIP_CACHE)
        if isinstance(skip_cache, dict):
            cached_skip = skip_cache.get(self.rel)
            if cached_skip and cached_skip[0] == self.stamp:
                return None, cached_skip[1]
        if self.data is None and self.stamp[1] > NOTE_IMPORT_MAX_BYTES:
            reason = large_non_note_reason(self._path())
            if reason:
                self.cache.setdefault(_SKIP_CACHE, {})[self.rel] = (self.stamp, reason)
                return None, reason
        doc, reason = parse_note(self.read())
        if reason:
            self.cache.setdefault(_SKIP_CACHE, {})[self.rel] = (self.stamp, reason)
        elif isinstance(skip_cache, dict):
            skip_cache.pop(self.rel, None)
        return doc, reason


class Note:
    def __init__(self, nid, title, body, category, archived, cached_hash=None):
        self.id, self.title, self.category, self.archived = nid, title, category, bool(archived)
        self._raw_body = body
        if cached_hash is not None:
            self._body = None
            self._doc = None
            self.hash = cached_hash
        else:
            parsed = json.loads(body)
            if not isinstance(parsed, dict):
                raise ValueError('노트 본문이 JSON 객체가 아닙니다.')
            self._body = parsed
            self._doc = file_doc(parsed)
            self.hash = doc_hash(self._doc)

    @property
    def body(self):
        if self._body is None:
            parsed = json.loads(self._raw_body)
            if not isinstance(parsed, dict):
                raise ValueError('노트 본문이 JSON 객체가 아닙니다.')
            self._body = parsed
        return self._body

    @property
    def doc(self):
        if self._doc is None:
            self._doc = file_doc(self.body)
        return self._doc

    def state(self):
        return (self.title, self.category, self.archived, self.hash)


def backup_folder(folder, destination):
    """ZIP of the folder's notes, settings, mirrors and trash (json/txt) before the first sync writes anything."""
    folder = Path(folder)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"bmk_notes-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    i = 2
    while target.exists():
        target = destination / f"{target.stem.split(' (')[0]} ({i}).zip"
        i += 1
    count = 0
    folder_resolved = folder.resolve()

    def in_root(candidate):
        try:
            candidate.resolve().relative_to(folder_resolved)
            return True
        except (OSError, ValueError):
            return False

    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for current, dirs, names in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if not (Path(current) / d).is_symlink() and in_root(Path(current) / d))
            for name in sorted(names):
                if Path(name).suffix.lower() in ('.json', '.txt'):
                    path = Path(current) / name
                    if not in_root(path):
                        continue
                    archive.write(path, path.relative_to(folder).as_posix())
                    count += 1
    return {'path': str(target), 'files': count}


class NoteFolderSync:
    def __init__(self, store, folder, cache=None):
        self.store = store
        self.db = store.db
        self._folder_text = str(folder or '').strip()
        self.root = Path(self._folder_text) if self._folder_text else Path()
        self.cache = cache if cache is not None else {}
        self.created = set()
        self._owned = None
        self._note_paths = None
        self.load_stamps()

    # ---- persisted stamp cache -----------------------------------------------------------------------
    def load_stamps(self):
        """재기동 후 첫 폴링에서 파일 재해싱·비-노트 재파싱을 줄이기 위해 영속 stamp 캐시를 읽습니다."""
        if not self._folder_text or self.fresh():
            return
        fkey = folder_key(self.root)
        if self.cache.get(_STAMPS_LOADED) == fkey:
            return
        saved = self.store.state(STAMPS_KEY)
        if isinstance(saved, dict) and saved.get('folder') == fkey:
            files = saved.get('files')
            if isinstance(files, dict):
                for rel, entry in files.items():
                    if (
                        isinstance(rel, str)
                        and rel not in self.cache
                        and isinstance(entry, list)
                        and len(entry) == 3
                        and isinstance(entry[0], int)
                        and isinstance(entry[1], int)
                        and isinstance(entry[2], str)
                    ):
                        self.cache[rel] = ((entry[0], entry[1]), entry[2])
            skips = saved.get('skip')
            if isinstance(skips, dict):
                skip_cache = self.cache.setdefault(_SKIP_CACHE, {})
                for rel, entry in skips.items():
                    if (
                        isinstance(rel, str)
                        and rel not in skip_cache
                        and isinstance(entry, list)
                        and len(entry) == 3
                        and isinstance(entry[0], int)
                        and isinstance(entry[1], int)
                        and isinstance(entry[2], str)
                    ):
                        skip_cache[rel] = ((entry[0], entry[1]), entry[2])
        self.cache[_STAMPS_LOADED] = fkey

    def save_stamps(self):
        """변경된 파일 stamp·비-노트 스킵 캐시만 app_state에 영속 저장합니다."""
        if not self._folder_text or self.fresh():
            return False
        fkey = folder_key(self.root)
        files = {}
        for rel, entry in self.cache.items():
            if isinstance(rel, str) and isinstance(entry, tuple) and len(entry) == 2:
                stamp, hashed = entry
                if isinstance(stamp, tuple) and len(stamp) == 2 and isinstance(hashed, str):
                    files[rel] = [int(stamp[0]), int(stamp[1]), hashed]
        skips = {}
        raw_skips = self.cache.get(_SKIP_CACHE)
        if isinstance(raw_skips, dict):
            for rel, entry in raw_skips.items():
                if isinstance(rel, str) and isinstance(entry, tuple) and len(entry) == 2:
                    stamp, reason = entry
                    if isinstance(stamp, tuple) and len(stamp) == 2 and isinstance(reason, str):
                        skips[rel] = [int(stamp[0]), int(stamp[1]), reason]
        payload = {'folder': fkey, 'files': files, 'skip': skips}
        if self.store.state(STAMPS_KEY) == payload:
            return False
        self.store.state(STAMPS_KEY, payload)
        self.cache[_STAMPS_LOADED] = fkey
        return True

    def _invalidate_file_cache(self, rel):
        self.cache.pop(rel, None)
        skip_cache = self.cache.get(_SKIP_CACHE)
        if isinstance(skip_cache, dict):
            skip_cache.pop(rel, None)

    def _invalidate_owned(self):
        self._owned = None
        self._note_paths = None

    def _load_owned(self):
        owned = {}
        note_paths = {}
        for nid, path in self.db.execute('SELECT note_id,path FROM note_sync'):
            key = path_key(path)
            owned.setdefault(key, set()).add(nid)
            note_paths[nid] = key
        self._owned = owned
        self._note_paths = note_paths

    # ---- stored state -------------------------------------------------------------------------------
    def base(self):
        value = self.store.state(BASE_KEY)
        return value if isinstance(value, dict) else {}

    def fresh(self):
        """True until a sync has been applied to this folder; links of another folder are ignored."""
        if not self._folder_text:
            return True
        return self.base().get('folder') != folder_key(self.root)

    def rows(self):
        if self.fresh():
            return {}
        return {row[0]: {'path': row[1], 'file_hash': row[2], 'doc_hash': row[3], 'title': row[4], 'category': row[5]}
                for row in self.db.execute('SELECT note_id,path,file_hash,doc_hash,title,category FROM note_sync')}

    def put_row(self, nid, path, file_hash, hashed, title, category):
        self.db.execute('INSERT OR REPLACE INTO note_sync VALUES(?,?,?,?,?,?)', (nid, path, file_hash, hashed, title, category))
        if self._owned is not None:
            old_key = self._note_paths.get(nid)
            new_key = path_key(path)
            if old_key and old_key != new_key:
                holders = self._owned.get(old_key)
                if holders is not None:
                    holders.discard(nid)
                    if not holders:
                        del self._owned[old_key]
            self._owned.setdefault(new_key, set()).add(nid)
            self._note_paths[nid] = new_key

    def drop_row(self, nid):
        self.db.execute('DELETE FROM note_sync WHERE note_id=?', (nid,))
        if self._owned is not None:
            old_key = self._note_paths.pop(nid, None)
            if old_key:
                holders = self._owned.get(old_key)
                if holders is not None:
                    holders.discard(nid)
                    if not holders:
                        del self._owned[old_key]

    def notes(self):
        notes, problems = {}, []
        notes_cache = self.cache.setdefault(_NOTES_CACHE, {})
        seen_ids = set()
        for record in self.db.execute('SELECT n.id,n.title,n.body,COALESCE(m.category,\'\'),COALESCE(m.archived,0) FROM notes n '
                                      'LEFT JOIN note_meta m ON m.note_id=n.id ORDER BY n.updated DESC,n.rowid DESC'):
            nid, title, raw_body, category, archived = record
            seen_ids.add(nid)
            cached = notes_cache.get(nid)
            if cached is not None and cached[0] == raw_body:
                notes[nid] = Note(nid, title, raw_body, category, archived, cached_hash=cached[1])
                continue
            try:
                note = Note(nid, title, raw_body, category, archived)
            except (ValueError, TypeError) as exc:
                notes_cache.pop(nid, None)
                problems.append({'title': title, 'path': None, 'reason': '앱 노트를 읽지 못함: ' + str(exc)})
            else:
                notes_cache[nid] = (raw_body, note.hash)
                notes[nid] = note
        for stale in set(notes_cache) - seen_ids:
            notes_cache.pop(stale, None)
        return notes, problems

    def note(self, nid):
        record = self.db.execute('SELECT n.id,n.title,n.body,COALESCE(m.category,\'\'),COALESCE(m.archived,0) FROM notes n '
                                 'LEFT JOIN note_meta m ON m.note_id=n.id WHERE n.id=?', (nid,)).fetchone()
        return Note(*record) if record else None

    # ---- folder ---------------------------------------------------------------------------------------
    def check_root(self):
        if not self._folder_text or not self.root.is_dir():
            raise NoteSyncError(f'노트 폴더를 찾을 수 없습니다: {self._folder_text or "(비어 있음)"}\n드라이브 연결과 설정의 폴더 경로를 확인하세요.')

    def scan(self, problems=None, collisions=None, blocked_links=None):
        """Note files by OS-normalized path key. Like the node: dot folders/files are hidden and the root holds no notes."""
        files, seen, top = {}, {}, os.fspath(self.root)

        root_resolved = self.root.resolve()

        def within_root(file_path):
            try:
                Path(file_path).resolve().relative_to(root_resolved)
                return True
            except (OSError, ValueError):
                return False

        def walk(dir_path, rel_prefix, is_top):
            try:
                with os.scandir(dir_path) as it:
                    entries = list(it)
            except OSError:
                return
            dirs = []
            json_entries = []
            for entry in entries:
                name = entry.name
                if name.startswith('.'):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not within_root(entry.path):
                            continue
                        dirs.append(entry)
                        continue
                    if not is_top and name.lower().endswith('.json') and entry.is_file(follow_symlinks=True):
                        if not within_root(entry.path):
                            rel_link = f'{rel_prefix}/{name}'
                            if blocked_links is not None:
                                blocked_links[path_key(rel_link)] = rel_link
                            if problems is not None:
                                problems.append({'title': None, 'path': rel_link, 'reason': '동기화 폴더 밖을 가리키는 심볼릭 링크는 읽지 않음'})
                            continue
                        json_entries.append(entry)
                except OSError:
                    continue
            if not is_top and json_entries:
                json_entries.sort(key=lambda e: e.name)
                for entry in json_entries:
                    try:
                        st = entry.stat(follow_symlinks=True)
                    except OSError:
                        continue
                    rel = f'{rel_prefix}/{entry.name}'
                    key = path_key(rel)
                    if key in seen:
                        seen[key].append(rel)
                        files.pop(key, None)
                        continue
                    seen[key] = [rel]
                    files[key] = Entry(self.root, rel, st, self.cache)
            dirs.sort(key=lambda e: e.name)
            for entry in dirs:
                sub_prefix = entry.name if not rel_prefix else f'{rel_prefix}/{entry.name}'
                walk(entry.path, sub_prefix, False)

        walk(top, '', True)
        present_rels = set()
        for key, rels in seen.items():
            present_rels.update(rels)
            if len(rels) > 1:
                if collisions is not None:
                    collisions[key] = list(rels)
                if problems is not None:
                    joined = ', '.join(rels)
                    problems.append({'title': None, 'path': rels[0],
                                     'reason': f'경로 키가 겹치는 파일({joined})이 있어 동기화에서 보류함 · 파일 이름을 바꾸세요'})
        # 폴더에서 사라진 파일의 오래된 캐시 항목을 정리합니다.
        for cached_rel in [k for k in self.cache if isinstance(k, str) and k not in present_rels]:
            self.cache.pop(cached_rel, None)
        skip_cache = self.cache.get(_SKIP_CACHE)
        if isinstance(skip_cache, dict):
            for cached_rel in [k for k in skip_cache if k not in present_rels]:
                skip_cache.pop(cached_rel, None)
        return files

    def abs(self, rel):
        parts = PurePosixPath(rel).parts
        if '..' in parts or not parts:
            raise NoteSyncError('노트 폴더 밖의 경로는 쓰지 않습니다: ' + rel)
        path = self.root.joinpath(*parts)
        root_resolved = self.root.resolve()
        # 존재하지 않는 새 파일/중간 분류 폴더까지 포함해 실제 경로가 동기화 루트 내부인지 검증합니다.
        for candidate in (path, path.parent):
            try:
                candidate.resolve(strict=False).relative_to(root_resolved)
            except (OSError, ValueError):
                raise NoteSyncError('노트 폴더 밖을 가리키는 경로는 읽거나 쓰지 않습니다: ' + rel)
        return path

    def outside_root(self, rel):
        try:
            self.abs(rel)
            return False
        except NoteSyncError:
            return True

    def too_long(self, rel):
        return len(os.path.abspath(str(self.abs(rel)))) > MAX_ABS_PATH

    def current_hash(self, path):
        try:
            return digest(path.read_bytes())
        except FileNotFoundError:
            return None

    # ---- planning (reads only) ---------------------------------------------------------------------------
    def plan(self, acknowledged_missing=None):
        self.check_root()
        fresh = self.fresh()
        rows = self.rows()
        notes, problems = self.notes()
        collisions = {}
        blocked_links = {}
        files = self.scan(problems, collisions, blocked_links)
        actions, conflicts = [], []
        deferred = 0
        ignored = Counter()
        owner = {}  # normalized file path -> note that keeps or takes it this round
        claimed = set()  # files accounted for (not imported as new notes)
        linked = {path_key(row['path']): nid for nid, row in rows.items()}
        missing, moving = [], []

        def conflict(kind, note, path):
            conflicts.append({'kind': kind, 'note_id': note.id, 'path': path, 'title': note.title,
                              'category': note.category, 'reason': KIND_REASONS[kind]})

        def link(note, entry_or_path, file_hash):
            rel = entry_or_path if isinstance(entry_or_path, str) else entry_or_path.rel
            actions.append({'op': 'link', 'note_id': note.id, 'path': rel, 'file_hash': file_hash, 'doc_hash': note.hash,
                            'title': note.title, 'category': note.category})

        def readable(entry):
            try:
                doc, reason = entry.note()
            except (OSError, ValueError) as exc:
                problems.append({'title': None, 'path': entry.rel, 'reason': '파일을 읽지 못함 · 다음 동기화에서 다시 확인: ' + str(exc)})
                return None
            if reason:
                problems.append({'title': None, 'path': entry.rel, 'reason': 'BMK 노트가 아닌 JSON: ' + reason})
                return None
            return doc

        # 1. Linked notes whose file is still there.
        for nid, row in rows.items():
            note = notes.get(nid)
            if note is None:
                actions.append({'op': 'unlink', 'note_id': nid})
                continue
            key = path_key(row['path'])
            if key in blocked_links or self.outside_root(row['path']):
                claimed.add(key)
                owner[key] = nid
                problems.append({'title': note.title, 'path': row['path'],
                                 'reason': '동기화 폴더 밖을 가리키는 심볼릭 링크가 있어 변경을 보류함'})
                continue
            if key in collisions:
                claimed.add(key)
                owner[key] = nid
                problems.append({'title': note.title, 'path': row['path'],
                                 'reason': f'경로 키가 겹치는 파일({", ".join(collisions[key])})이 있어 변경을 보류함 · 파일 이름을 바꾸세요'})
                continue
            entry = files.get(key)
            if entry is None:
                missing.append((note, row))
                continue
            claimed.add(key)
            try:
                file_changed = entry.digest() != row['file_hash']
            except (OSError, ValueError) as exc:
                problems.append({'title': note.title, 'path': row['path'], 'reason': '파일을 읽지 못함: ' + str(exc)})
                owner[key] = nid
                continue
            content_changed = note.hash != row['doc_hash']
            renamed = (note.title, note.category) != (row['title'], row['category'])
            if note.archived:
                if file_changed:
                    if readable(entry) is not None:
                        conflict('archived', note, row['path'])
                else:
                    actions.append({'op': 'trash', 'note_id': nid, 'path': row['path'], 'file_hash': row['file_hash']})
                owner[key] = nid
                continue
            # A new title that keeps the same file name (e.g. "a:b" and "a_b") is not a move.
            target = note_path(note.title, note.category) if renamed else row['path']
            relocated = target != row['path']
            if not file_changed and not content_changed and not renamed and entry.rel != row['path']:
                # Renamed in ComfyUI only by letter case (Windows sees the same file).
                owner[key] = nid
                actions.append({'op': 'update', 'note_id': nid, 'path': entry.rel, 'app': note.state(),
                                'title': title_for(entry.rel, note.title), 'category': category_for(entry.rel, note.category)})
                continue
            if not file_changed:
                if relocated:
                    moving.append((note, row, target, content_changed))
                    continue
                owner[key] = nid
                if content_changed:
                    actions.append({'op': 'write', 'note_id': nid, 'path': row['path'], 'expected': row['file_hash'],
                                    'data': encode(note.doc), 'doc_hash': note.hash, 'title': note.title, 'category': note.category})
                elif renamed:
                    link(note, entry, row['file_hash'])
                continue
            owner[key] = nid
            doc = readable(entry)
            if doc is None:
                continue
            if not content_changed and not relocated:
                if takes_nothing(note.body, doc):
                    link(note, entry, entry.digest())  # same content saved again
                else:
                    actions.append({'op': 'update', 'note_id': nid, 'path': entry.rel, 'app': note.state(),
                                    'title': note.title, 'category': note.category})
            elif takes_nothing(note.body, doc) and not relocated:
                link(note, entry, entry.digest())  # both sides made the same change
            else:
                conflict('both', note, entry.rel)

        # 2. Notes renamed or moved to another folder in the app.
        # A file name another note moves away from, sends to .trash or lost in the folder (its link is settled
        # this round) is taken next round, so two notes never share one file.
        gone = {path_key(row['path']) for _, row in missing}
        vacating = {path_key(row['path']) for _, row, _, _ in moving} | {path_key(a['path']) for a in actions if a['op'] == 'trash'} | gone
        for note, row, _, _ in moving:
            owner.setdefault(path_key(row['path']), note.id)
        destinations = {path_key(row['path']): path_key(target) for _, row, target, _ in moving}

        def wait(note, rel):
            nonlocal deferred
            deferred += 1
            problems.append({'title': note.title, 'path': rel, 'reason': '다른 노트가 쓰던 파일 이름이 비기를 기다림 · 다음 동기화에서 씀'})

        def swapping(key):
            seen, current = set(), key
            while current in destinations and current not in seen:
                seen.add(current)
                current = destinations[current]
                if current == key:
                    return True
            return False

        for note, row, target, content_changed in moving:
            key, tkey = path_key(row['path']), path_key(target)
            if tkey in blocked_links or self.outside_root(target):
                problems.append({'title': note.title, 'path': target, 'reason': '동기화 폴더 밖을 가리키는 경로에는 옮기지 않음'})
            elif self.too_long(target):
                problems.append({'title': note.title, 'path': target, 'reason': f'경로가 {MAX_ABS_PATH}자를 넘어 옮기지 않음 · 이름이나 분류를 줄이세요'})
            elif tkey in collisions:
                problems.append({'title': note.title, 'path': target,
                                 'reason': f'경로 키가 겹치는 파일({", ".join(collisions[tkey])})이 있어 옮기지 않음 · 파일 이름을 정리하세요'})
            elif tkey != key and tkey in vacating:
                if swapping(key):
                    conflict('swap', note, row['path'])
                else:
                    wait(note, target)
            elif tkey != key and tkey in owner:
                conflict('duplicate', note, row['path'])
            elif tkey != key and tkey in files:
                owner[tkey] = note.id
                claimed.add(tkey)
                if readable(files[tkey]) is None:  # a workflow or other JSON is never replaced
                    problems.append({'title': note.title, 'path': target, 'reason': '이 이름에 노트가 아닌 파일이 있어 옮기지 않음 · 노트 이름을 바꾸세요'})
                else:
                    conflict('occupied', note, files[tkey].rel)
            else:
                owner[tkey] = note.id
                actions.append({'op': 'move', 'note_id': note.id, 'old': row['path'], 'path': target, 'file_hash': row['file_hash'],
                                'data': encode(note.doc) if content_changed else None, 'doc_hash': note.hash,
                                'title': note.title, 'category': note.category})

        # 3. Linked files gone from their place: renamed or moved in ComfyUI (same bytes elsewhere), else deleted.
        loose = {}
        collision_hashes = {}
        if missing:
            for key, entry in files.items():
                if key in claimed or key in linked:
                    continue
                try:
                    loose.setdefault(entry.digest(), []).append(key)
                except (OSError, ValueError):
                    pass
            for rels in collisions.values():
                for rel in rels:
                    try:
                        with (self.root / rel).open('rb') as stream:
                            hashed = hashlib.file_digest(stream, 'sha256').hexdigest()
                        collision_hashes.setdefault(hashed, []).append(rel)
                    except OSError:
                        pass
        wanted = Counter(row['file_hash'] for _, row in missing)
        archives = 0
        missing_items = []
        for note, row in missing:
            candidates = loose.get(row['file_hash'], [])
            if len(candidates) == 1 and wanted[row['file_hash']] == 1 and candidates[0] not in owner:
                key = candidates[0]
                entry = files[key]
                claimed.add(key)
                owner[key] = note.id
                unchanged = note.hash == row['doc_hash'] and (note.title, note.category) == (row['title'], row['category'])
                if note.archived:
                    actions.append({'op': 'trash', 'note_id': note.id, 'path': entry.rel, 'file_hash': row['file_hash']})
                elif unchanged:
                    actions.append({'op': 'update', 'note_id': note.id, 'path': entry.rel, 'app': note.state(),
                                    'title': title_for(entry.rel, note.title), 'category': category_for(entry.rel, note.category)})
                else:
                    conflict('both', note, entry.rel)
            elif row['file_hash'] in collision_hashes:
                problems.append({'title': note.title, 'path': row['path'],
                                 'reason': f'이동된 파일 후보가 경로 키 충돌({", ".join(collision_hashes[row["file_hash"]])})에 있어 보관을 보류함 · 파일 이름을 정리하세요'})
            elif note.archived:
                missing_items.append((note.id, row['path'], 'unlink'))
                actions.append({'op': 'unlink', 'note_id': note.id})
            elif note.hash != row['doc_hash'] or (note.title, note.category) != (row['title'], row['category']):
                missing_items.append((note.id, row['path'], 'deleted'))
                conflict('deleted', note, row['path'])
            else:
                missing_items.append((note.id, row['path'], 'archive'))
                actions.append({'op': 'archive', 'note_id': note.id, 'path': row['path'], 'app': note.state()})
                archives += 1

        # 4. App notes not linked yet: link to an identical file, write a new file, or report the name clash.
        leaving = {path_key(a['old']) for a in actions if a['op'] == 'move'} | {path_key(a['path']) for a in actions if a['op'] == 'trash'} | gone
        for note in notes.values():
            if note.id in rows or note.archived:
                continue
            target = note_path(note.title, note.category)
            tkey = path_key(target)
            if tkey in blocked_links or self.outside_root(target):
                problems.append({'title': note.title, 'path': target, 'reason': '동기화 폴더 밖을 가리키는 경로에는 쓰지 않음'})
                continue
            if self.too_long(target):
                problems.append({'title': note.title, 'path': target, 'reason': f'경로가 {MAX_ABS_PATH}자를 넘어 쓰지 않음 · 이름이나 분류를 줄이세요'})
                continue
            if tkey in collisions:
                problems.append({'title': note.title, 'path': target,
                                 'reason': f'경로 키가 겹치는 파일({", ".join(collisions[tkey])})이 있어 쓰지 않음 · 파일 이름을 정리하세요'})
                continue
            if tkey in leaving:
                wait(note, target)
                continue
            if tkey in owner:
                conflict('duplicate', note, None)
                continue
            if tkey in files:
                owner[tkey] = note.id
                claimed.add(tkey)
                entry = files[tkey]
                doc = readable(entry)
                if doc is None:
                    problems.append({'title': note.title, 'path': target, 'reason': '이 이름의 파일을 노트로 읽지 못해 쓰지 않음 · 노트 이름을 바꾸거나 파일을 확인하세요'})
                    continue
                if takes_nothing(note.body, doc):
                    link(note, entry, entry.digest())
                else:
                    conflict('occupied', note, entry.rel)
                continue
            owner[tkey] = note.id
            actions.append({'op': 'write', 'note_id': note.id, 'path': target, 'expected': None, 'data': encode(note.doc),
                            'doc_hash': note.hash, 'title': note.title, 'category': note.category})

        # 5. Files nobody has: new notes from ComfyUI.
        for key, entry in files.items():
            if key in claimed or key in owner or key in linked:
                continue
            try:
                doc, reason = entry.note()
            except (OSError, ValueError) as exc:
                problems.append({'title': None, 'path': entry.rel, 'reason': '파일을 읽지 못함 · 다음 동기화에서 다시 확인: ' + str(exc)})
                continue
            if reason:
                ignored[reason] += 1
                continue
            actions.append({'op': 'import', 'path': entry.rel, 'title': title_for(entry.rel), 'category': path_category(entry.rel)})

        counts = Counter(action['op'] for action in actions)
        new_dirs = Counter()
        for action in actions:
            if action['op'] in ('write', 'move'):
                parent = PurePosixPath(action['path']).parent
                if not self.abs(parent.as_posix()).is_dir():
                    new_dirs[parent.as_posix()] += 1
        imports = counts['import']
        missing_count = len(missing_items)
        ack_missing = set(acknowledged_missing or ())
        new_missing = [item for item in missing_items if item not in ack_missing]
        blocked = None
        if missing_count >= MASS_MISSING and new_missing:
            blocked = 'missing'
        elif imports >= NOTE_IMPORT_CONFIRM and not fresh:
            blocked = 'imports'
        return {'folder': str(self.root), 'fresh': fresh, 'actions': actions, 'conflicts': conflicts, 'problems': problems,
                'counts': dict(counts), 'archives': archives, 'missing': missing_count, 'missing_items': missing_items,
                'deferred': deferred, 'ignored': dict(ignored), 'new_dirs': dict(new_dirs), 'blocked': blocked, 'files': len(files)}

    # ---- applying --------------------------------------------------------------------------------------------
    def apply(self, plan):
        """Carry out a plan. Every action checks its side again first; changed items wait for the next sync."""
        report = {'folder': plan['folder'], 'written': 0, 'moved': 0, 'trashed': 0, 'linked': 0, 'imported': [], 'updated': [],
                  'archived': [], 'skipped': 0, 'failed': [], 'conflicts': plan['conflicts'], 'problems': plan['problems'],
                  'deferred': plan['deferred'], 'ignored': plan.get('ignored', {}), 'missing_items': plan.get('missing_items', [])}
        with SYNC_LOCK, NOTE_IMPORT_LOCK:
            self.check_root()
            if self.fresh() != plan['fresh']:
                raise NoteSyncError('동기화 기준이 바뀌었습니다. 다시 동기화하세요.')
            base = self.base()
            self.created = set(base.get('dirs') or []) if not plan['fresh'] else set()
            if plan['fresh']:
                with self.db:
                    self.db.execute('DELETE FROM note_sync')
                self.store.state(BASE_KEY, {'folder': folder_key(self.root), 'dirs': []})
            self._invalidate_owned()
            try:
                for action in plan['actions']:
                    try:
                        getattr(self, '_' + action['op'])(action, report)
                    except Changed:
                        report['skipped'] += 1
                    except Exception as exc:
                        if self.db.in_transaction:
                            self.db.rollback()
                        self._invalidate_owned()
                        report['failed'].append({'path': action.get('path') or action.get('note_id'), 'error': str(exc)})
            finally:
                self._invalidate_owned()
                self.store.state(BASE_KEY, {'folder': folder_key(self.root), 'dirs': sorted(self.created)})
                self.save_stamps()
        return report

    def _commit_row(self, *values):
        with self.db:
            self.put_row(*values)

    def owned(self, rel, nid):
        """Raise Changed while another note is linked to this file name; one file never belongs to two notes."""
        if self._owned is None:
            self._load_owned()
        holders = self._owned.get(path_key(rel))
        if holders and (len(holders) > 1 or nid not in holders):
            raise Changed()

    def _link(self, a, report):
        self.owned(a['path'], a['note_id'])
        self._commit_row(a['note_id'], a['path'], a['file_hash'], a['doc_hash'], a['title'], a['category'])
        report['linked'] += 1

    def _unlink(self, a, report):
        with self.db:
            self.drop_row(a['note_id'])

    def _write(self, a, report):
        self.owned(a['path'], a['note_id'])
        self.write_file(a['path'], a['data'], a['expected'])
        self._commit_row(a['note_id'], a['path'], digest(a['data']), a['doc_hash'], a['title'], a['category'])
        report['written'] += 1

    def _move(self, a, report):
        row = self.db.execute('SELECT doc_hash FROM note_sync WHERE note_id=?', (a['note_id'],)).fetchone()
        self.owned(a['path'], a['note_id'])
        self.move_file(a['old'], a['path'], a['file_hash'])
        file_hash, hashed = a['file_hash'], row[0] if row else a['doc_hash']
        if a['data'] is not None:
            try:
                self.write_file(a['path'], a['data'], a['file_hash'])
                file_hash, hashed = digest(a['data']), a['doc_hash']
            except Changed:
                pass  # moved; the new content is written next time unless the file changed meanwhile
        self._commit_row(a['note_id'], a['path'], file_hash, hashed, a['title'], a['category'])
        report['moved'] += 1

    def _trash(self, a, report):
        self.trash_file(a['path'], a['file_hash'])
        with self.db:
            self.drop_row(a['note_id'])
        report['trashed'] += 1

    def _read_note(self, rel):
        path = self.abs(rel)
        if path.stat().st_size > NOTE_IMPORT_MAX_BYTES:
            reason = large_non_note_reason(path)
            if reason:
                raise ValueError('BMK 노트가 아닌 JSON: ' + reason)
        data = path.read_bytes()
        doc, reason = parse_note(data)
        if reason:
            raise ValueError('BMK 노트가 아닌 JSON: ' + reason)
        return data, doc

    def _update(self, a, report):
        data, doc = self._read_note(a['path'])
        self.db.execute('BEGIN IMMEDIATE')
        try:
            note = self.note(a['note_id'])
            if note is None or note.state() != tuple(a['app']):
                raise Changed()
            self.owned(a['path'], note.id)
            body = merged_body(note.body, doc)
            hashed = doc_hash(file_doc(body))
            self.put_row(note.id, a['path'], digest(data), hashed, a['title'], a['category'])
            if canonical_json(body) == canonical_json(note.body) and (a['title'], a['category']) == (note.title, note.category):
                self.db.commit()
            else:
                self.store.save_note(a['title'], body, note.id, a['category'])  # commits with the link
                self.cache.setdefault(_NOTES_CACHE, {})[note.id] = (json_text(body), hashed)
                report['updated'].append(note.id)
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            self._invalidate_owned()
            raise

    def _import(self, a, report):
        data, doc = self._read_note(a['path'])
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.owned(a['path'], None)
            nid = uuid.uuid4().hex
            hashed = doc_hash(doc)
            self.put_row(nid, a['path'], digest(data), hashed, a['title'], a['category'])
            self.store.save_note(a['title'], doc, nid, a['category'])  # commits with the link
            self.cache.setdefault(_NOTES_CACHE, {})[nid] = (json_text(doc), hashed)
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            self._invalidate_owned()
            raise
        report['imported'].append(nid)

    def _archive(self, a, report):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            note = self.note(a['note_id'])
            if note is None or note.state() != tuple(a['app']) or self.abs(a['path']).exists():
                raise Changed()
            self.drop_row(note.id)
            self.store.archive_note(note.id, True)  # commits with the unlink
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            self._invalidate_owned()
            raise
        report['archived'].append(a['note_id'])

    # ---- file operations ---------------------------------------------------------------------------------------
    def ensure_dir(self, folder):
        missing = []
        current = folder
        while not current.exists() and current != self.root and self.root in current.parents:
            missing.append(current)
            current = current.parent
        folder.mkdir(parents=True, exist_ok=True)
        for path in missing:
            self.created.add(path.relative_to(self.root).as_posix())

    def tidy(self, folder):
        """Remove empty folders this app created, from the given folder upward."""
        while folder != self.root and self.root in folder.parents:
            rel = folder.relative_to(self.root).as_posix()
            if rel not in self.created:
                return
            try:
                folder.rmdir()
            except OSError:
                return
            self.created.discard(rel)
            folder = folder.parent

    def write_file(self, rel, data, expected):
        """Write through a unique dot temp file; replace only while the file is as expected (None: still absent)."""
        path = self.abs(rel)
        if len(os.path.abspath(str(path))) > MAX_ABS_PATH:
            raise NoteSyncError(f'경로가 {MAX_ABS_PATH}자를 넘습니다: {rel}')
        self.ensure_dir(path.parent)
        temp = None
        created = False
        try:
            while True:
                candidate = path.with_name(f'.bmk-{uuid.uuid4().hex[:8]}.tmp')
                try:
                    handle = open(candidate, 'xb')
                except FileExistsError:
                    continue
                temp = candidate
                created = True
                break
            with handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            def replace():
                # Checked again before every attempt: ComfyUI may save while the file is briefly locked.
                if expected is None:
                    try:
                        if os.name == 'nt':
                            os.rename(temp, path)  # atomic no-overwrite on Windows
                        else:
                            os.link(temp, path)
                    except FileExistsError:
                        self._invalidate_file_cache(rel)
                        raise Changed()
                    return
                if self.current_hash(path) != expected:
                    self._invalidate_file_cache(rel)
                    raise Changed()
                os.replace(temp, path)
            _retry(replace)
        finally:
            if created and temp is not None:
                try:
                    temp.unlink()
                except FileNotFoundError:
                    pass
        self._invalidate_file_cache(rel)

    def move_file(self, old, new, expected):
        source, target = self.abs(old), self.abs(new)

        def unchanged():
            if self.current_hash(source) != expected or (target.exists() and not os.path.samefile(source, target)):
                self._invalidate_file_cache(old)
                self._invalidate_file_cache(new)
                raise Changed()
        unchanged()
        self.ensure_dir(target.parent)

        def rename():
            unchanged()
            os.rename(source, target)
        try:
            _retry(rename)
        except BaseException:
            self.tidy(target.parent)
            raise
        mirror, mirror_target = source.with_suffix('.txt'), target.with_suffix('.txt')
        if mirror.exists():
            if mirror_target.exists() and not os.path.samefile(mirror, mirror_target):
                self.to_trash(mirror)
            else:
                _retry(lambda: os.rename(mirror, mirror_target))
        self._invalidate_file_cache(old)
        self._invalidate_file_cache(new)
        self.tidy(source.parent)

    def trash_file(self, rel, expected=None):
        """Move a note file and its .txt mirror to .trash like ComfyUI; expected=None skips the content check."""
        path = self.abs(rel)

        def unchanged():
            if expected is not None and self.current_hash(path) != expected:
                self._invalidate_file_cache(rel)
                raise Changed()
        moved = self.to_trash(path, unchanged)
        mirror = path.with_suffix('.txt')
        if mirror.exists():
            self.to_trash(mirror)
        self._invalidate_file_cache(rel)
        self.tidy(path.parent)
        return moved

    def to_trash(self, path, check=None):
        trash = self.abs('.trash')
        trash.mkdir(exist_ok=True)
        # .trash 자체가 외부 정션·링크로 대체된 경우 이동을 차단합니다.
        try:
            trash.resolve().relative_to(self.root.resolve())
        except (OSError, ValueError):
            raise NoteSyncError('동기화 폴더 밖의 .trash 경로로는 파일을 옮기지 않습니다.')
        base = time.strftime('%Y%m%d_%H%M%S') + '_' + path.name

        def move():
            if check:
                check()
            target = trash / base
            i = 2
            while target.exists():
                target = trash / f'{base} ({i})'
                i += 1
            os.rename(path, target)
            return target
        return _retry(move)

    # ---- conflict resolution ------------------------------------------------------------------------------------
    def resolve(self, nid, path, keep):
        """Settle one conflict from the current state: keep='app' writes the app note, keep='file' takes the file."""
        with SYNC_LOCK, NOTE_IMPORT_LOCK:
            self.check_root()
            if self.fresh():
                raise NoteSyncError('먼저 노트 폴더 동기화를 실행하세요.')
            base = self.base()
            self.created = set(base.get('dirs') or [])
            try:
                note = self.note(nid)
                if note is None:
                    raise NoteSyncError('앱 노트를 찾을 수 없습니다.')
                rows = self.rows()
                others = {path_key(row['path']) for other, row in rows.items() if other != nid}
                own = rows.get(nid)
                if keep == 'app':
                    self._keep_app(note, own, path, others)
                else:
                    self._keep_file(note, own, path, others)
            finally:
                self._invalidate_owned()
                self.store.state(BASE_KEY, {'folder': folder_key(self.root), 'dirs': sorted(self.created)})
                self.save_stamps()

    def replaceable(self, rel, own=None):
        """Only valid BMK note files are replaced or moved to .trash; returns the verified byte digest."""
        try:
            data, _ = self._read_note(rel)
        except (OSError, ValueError) as exc:
            raise NoteSyncError(f'{rel}: 노트 파일이 아니어서 바꾸지 않습니다 ({exc}). 노트 이름이나 분류를 바꾸세요.')
        return digest(data)

    def _keep_app(self, note, own, path, others):
        def unique_paths(items):
            seen, out = set(), []
            for rel in items:
                k = path_key(rel)
                if k not in seen:
                    seen.add(k)
                    out.append(rel)
            return out

        olds = [rel for rel in (path, own['path'] if own else None) if rel]
        if note.archived:
            targets = [rel for rel in unique_paths(olds) if path_key(rel) not in others and self.abs(rel).exists()]
            verified = {rel: self.replaceable(rel, own) for rel in targets}
            for rel in targets:
                try:
                    self.trash_file(rel, verified[rel])
                except Changed:
                    raise NoteSyncError(f'{rel}: 충돌 해결 중 파일이 바뀌어 보류했습니다. 다시 동기화한 뒤 확인하세요.')
            with self.db:
                self.drop_row(note.id)
            return
        target = note_path(note.title, note.category)
        if path_key(target) in others:
            raise NoteSyncError('같은 파일 이름을 쓰는 다른 노트가 있습니다. 노트 이름이나 분류를 바꾸세요.')
        if self.too_long(target):
            raise NoteSyncError(f'경로가 {MAX_ABS_PATH}자를 넘습니다: {target}')
        replaced = [rel for rel in unique_paths(olds + [target]) if path_key(rel) not in others and self.abs(rel).exists()]
        verified = {rel: self.replaceable(rel, own) for rel in replaced}  # check every file before moving any
        for rel in replaced:
            # The replaced files stay recoverable in .trash.
            try:
                self.trash_file(rel, verified[rel])
            except Changed:
                raise NoteSyncError(f'{rel}: 충돌 해결 중 파일이 바뀌어 보류했습니다. 다시 동기화한 뒤 확인하세요.')
        data = encode(note.doc)
        try:
            self.write_file(target, data, None)
        except Changed:
            raise NoteSyncError(f'{target}: 충돌 해결 중 파일이 바뀌어 보류했습니다. 다시 동기화한 뒤 확인하세요.')
        self._commit_row(note.id, target, digest(data), note.hash, note.title, note.category)

    def _keep_file(self, note, own, path, others):
        if not path or not self.abs(path).exists():
            # The file is gone: the app follows the folder and archives the note.
            self.db.execute('BEGIN IMMEDIATE')
            try:
                self.drop_row(note.id)
                self.store.archive_note(note.id, True)
            except BaseException:
                if self.db.in_transaction:
                    self.db.rollback()
                raise
            return
        if path_key(path) in others:
            raise NoteSyncError('이 파일은 다른 노트와 연결돼 있습니다.')
        data, doc = self._read_note(path)
        title, category = title_for(path, note.title), category_for(path, note.category)
        body = merged_body(note.body, doc)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.put_row(note.id, path, digest(data), doc_hash(file_doc(body)), title, category)
            self.db.execute('UPDATE note_meta SET archived=0 WHERE note_id=?', (note.id,))
            self.store.save_note(title, body, note.id, category)  # commits the link and the restored note
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            raise


def forget_file_base(store, nid):
    """Treat the file as changed once more: an edit made while the sync updated this note becomes a conflict."""
    with store.db:
        store.db.execute("UPDATE note_sync SET file_hash='' WHERE note_id=?", (nid,))


def plan_question(plan):
    """Summary shown before the first sync of a folder (or a large change)."""
    counts = plan['counts']
    folders = sorted(plan['new_dirs'].items(), key=lambda item: (-item[1], item[0]))
    lines = ['폴더: ' + plan['folder'], f"노트 파일 {plan['files']:,}개를 확인했습니다.",
             f"같은 내용으로 연결: {counts.get('link', 0):,}개",
             f"폴더 → 앱 새 노트: {counts.get('import', 0):,}개",
             f"앱 → 폴더 새 파일: {sum(1 for a in plan['actions'] if a['op'] == 'write' and a['expected'] is None):,}개",
             f"앱 → 폴더 내용 변경: {sum(1 for a in plan['actions'] if a['op'] == 'write' and a['expected'] is not None):,}개 / 이동: {counts.get('move', 0):,}개",
             f"폴더에서 사라져 보관함으로: {counts.get('archive', 0):,}개 / 휴지통(.trash)으로: {counts.get('trash', 0):,}개",
             f"충돌 (어느 쪽도 바꾸지 않음): {len(plan['conflicts']):,}개"]
    if plan.get('missing', 0) > plan.get('archives', 0):
        deleted_conflicts = sum(1 for item in plan['conflicts'] if item['kind'] == 'deleted')
        lines.append(f"폴더에서 사라진 연결 파일: {plan['missing']:,}개 (보관함으로 {plan['archives']:,}개 · 편집 충돌 유지 {deleted_conflicts:,}개)")
    if plan['problems']:
        lines.append(f"건너뜀: {len(plan['problems']):,}개 (경로 길이·읽기 오류 등)")
    if folders:
        lines.append('새로 만들 폴더: ' + ', '.join(f'{name} ({count:,})' for name, count in folders[:5]) + (f' 외 {len(folders) - 5:,}곳' if len(folders) > 5 else ''))
    return '\n'.join(lines)


def report_summary(report):
    """One status line for a finished sync."""
    parts = []
    for count, label in ((report['written'], '파일 씀'), (report['moved'], '파일 이동'), (report['trashed'], '휴지통으로'),
                         (len(report['imported']), '새 노트'), (len(report['updated']), '앱 노트 갱신'), (len(report['archived']), '보관함으로')):
        if count:
            parts.append(f'{label} {count:,}개')
    if report['conflicts']:
        parts.append(f"충돌 {len(report['conflicts']):,}개")
    if report['failed']:
        parts.append(f"실패 {len(report['failed']):,}개")
    return ' · '.join(parts)


def conflict_label(item):
    where = (item['category'] or UNSORTED) + ' / ' + item['title']
    return f"{where} — {item['reason']}" + (f"\n    파일: {item['path']}" if item.get('path') else '')


def format_note_for_diff(title, category, doc):
    """노트 제목·분류·본문·LoRA·추가 필드를 줄 단위 Diff 비교용 일관 텍스트로 포맷합니다."""
    if not isinstance(doc, dict):
        return f'제목: {title or UNTITLED}\n분류: {category or UNSORTED}\n'
    lines = [
        f'제목: {title or UNTITLED}',
        f'분류: {category or UNSORTED}',
        '',
        '[프롬프트]',
        *(str(doc.get('prompt', '')).splitlines() or ['']),
        '',
        '[네거티브]',
        *(str(doc.get('negative', '')).splitlines() or ['']),
    ]
    loras = doc.get('loras')
    if isinstance(loras, list) and loras:
        lines.extend(['', '[LoRA]'])
        for entry in loras:
            if isinstance(entry, dict):
                name = str(entry.get('name', ''))
                weight = entry.get('weight', 1.0)
                enabled = 'ON' if entry.get('enabled', True) else 'OFF'
                extra_lora = {k: v for k, v in entry.items() if k not in ('name', 'weight', 'enabled')}
                line = f'{name} | weight={weight} | {enabled}'
                if extra_lora:
                    line += ' | ' + json.dumps(extra_lora, ensure_ascii=False, sort_keys=True)
                lines.append(line)
            else:
                lines.append(json.dumps(entry, ensure_ascii=False, sort_keys=True))
    notes = str(doc.get('notes', ''))
    if notes:
        lines.extend(['', '[메모]', *notes.splitlines()])
    extras = {
        k: v
        for k, v in doc.items()
        if k not in APP_FIELDS and k not in ('prompt', 'negative', 'notes', 'loras')
    }
    if extras:
        lines.extend(['', '[추가 필드]'])
        lines.extend(json.dumps(extras, ensure_ascii=False, indent=2, sort_keys=True).splitlines())
    return '\n'.join(lines)


def describe_diff_summary(left_title, left_cat, left_doc, right_title, right_cat, right_doc):
    """두 노트 버전 간 달라진 영역을 한 줄 요약으로 반환합니다."""
    if right_doc is None:
        return '폴더에 파일이 없거나 읽을 수 없음'
    if left_doc is None:
        return '앱 노트를 읽을 수 없음'
    changed = []
    if (left_title or '') != (right_title or ''):
        changed.append('제목')
    if (left_cat or '') != (right_cat or ''):
        changed.append('분류')
    if left_doc.get('prompt', '') != right_doc.get('prompt', ''):
        changed.append('프롬프트')
    if left_doc.get('negative', '') != right_doc.get('negative', ''):
        changed.append('네거티브')
    if left_doc.get('loras', []) != right_doc.get('loras', []):
        changed.append('LoRA')
    if left_doc.get('notes', '') != right_doc.get('notes', ''):
        changed.append('메모')
    left_extra = {k: v for k, v in left_doc.items() if k not in APP_FIELDS and k not in ('prompt', 'negative', 'notes', 'loras')}
    right_extra = {k: v for k, v in right_doc.items() if k not in APP_FIELDS and k not in ('prompt', 'negative', 'notes', 'loras')}
    if left_extra != right_extra:
        changed.append('추가 필드')
    return ' · '.join(changed) + ' 다름' if changed else '표시 내용 동일 (메타/서식 차이)'


def compute_side_by_side_diff(left_text, right_text):
    """두 텍스트를 1:1 행 정렬된 좌/우 Diff 라인과 태그('equal'/'delete'/'insert'/'replace'/'empty')로 변환합니다."""
    left_src = left_text.splitlines()
    right_src = right_text.splitlines()
    matcher = difflib.SequenceMatcher(None, left_src, right_src)
    left_lines, right_lines, left_tags, right_tags = [], [], [], []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for offset in range(i2 - i1):
                left_lines.append(left_src[i1 + offset])
                right_lines.append(right_src[j1 + offset])
                left_tags.append('equal')
                right_tags.append('equal')
        elif tag == 'replace':
            span = max(i2 - i1, j2 - j1)
            for offset in range(span):
                if i1 + offset < i2:
                    left_lines.append(left_src[i1 + offset])
                    left_tags.append('replace')
                else:
                    left_lines.append('')
                    left_tags.append('empty')
                if j1 + offset < j2:
                    right_lines.append(right_src[j1 + offset])
                    right_tags.append('replace')
                else:
                    right_lines.append('')
                    right_tags.append('empty')
        elif tag == 'delete':
            for offset in range(i2 - i1):
                left_lines.append(left_src[i1 + offset])
                right_lines.append('')
                left_tags.append('delete')
                right_tags.append('empty')
        elif tag == 'insert':
            for offset in range(j2 - j1):
                left_lines.append('')
                right_lines.append(right_src[j1 + offset])
                left_tags.append('empty')
                right_tags.append('insert')
    return left_lines, right_lines, left_tags, right_tags


def compute_unified_diff(left_text, right_text, from_label='앱', to_label='파일'):
    """통합(unified) Diff 문자열을 생성합니다."""
    lines = list(
        difflib.unified_diff(
            left_text.splitlines(),
            right_text.splitlines(),
            fromfile=from_label,
            tofile=to_label,
            lineterm='',
            n=3,
        )
    )
    return '\n'.join(lines) if lines else '(변경된 줄이 없습니다)'
