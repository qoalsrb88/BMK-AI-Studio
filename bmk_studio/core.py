from __future__ import annotations

import hashlib
import math
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from .schema import ALL_SCHEMA, FTS_SCHEMA, SCHEMA_VERSION

EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.exr'}

def connect_db(path, *, wal=False):
    """공통 SQLite 성능 PRAGMA(busy_timeout·temp_store·cache_size)를 적용해 연결을 엽니다."""
    db = sqlite3.connect(path)
    db.execute('PRAGMA busy_timeout = 5000')
    db.execute('PRAGMA temp_store = MEMORY')
    db.execute('PRAGMA cache_size = -16000')
    mode = db.execute('PRAGMA journal_mode = WAL' if wal else 'PRAGMA journal_mode').fetchone()[0]
    # WAL이 실제 활성화된 경우에만 synchronous=NORMAL을 쓰고, 비-WAL 폴백에서는 기본 FULL을 유지합니다.
    if isinstance(mode, str) and mode.lower() == 'wal':
        db.execute('PRAGMA synchronous = NORMAL')
    return db

def data_dir():
    from .data_location import check_directory,resolve_directory
    return check_directory(resolve_directory())

def json_text(value):
    def fallback(v):
        if isinstance(v, bytes):
            return v.decode('utf-8', errors='replace')
        return str(v)
    return json.dumps(value, ensure_ascii=False, indent=2, default=fallback)

def compact_json_text(value):
    """DB 대용량 점수 캐시용 compact JSON 직렬화(기존 pretty JSON 읽기와 100% 하위 호환)."""
    def fallback(v):
        if isinstance(v, bytes):
            return v.decode('utf-8', errors='replace')
        return str(v)
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), default=fallback)

def fingerprint(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def load_image(path):
    from PIL import Image, ImageOps
    from .color import high_precision,display_high_precision
    if high_precision(path):return display_high_precision(path)
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert('RGBA')

def _oriented_size(size, exif):
    """EXIF Orientation 태그(274)만으로 픽셀 디코딩 없이 회전 후 (width, height)를 계산합니다."""
    w, h = size
    orientation = exif.get(274, 1) if exif else 1
    return (h, w) if orientation in (5, 6, 7, 8) else (w, h)


def inspect_image(path):
    from PIL import Image, ExifTags, UnidentifiedImageError
    from .metadata import details
    from .vendor.bmk_prompt_from_image import (
        _get_exif_no_decode,
        _png_has_trailing_metadata,
        _read_metadata_from_image,
        extract_prompts,
        _decode_user_comment,
    )
    path = Path(path).resolve()
    if path.suffix.lower()=='.exr':
        import OpenEXR
        with OpenEXR.File(str(path),header_only=True) as file:
            info=file.header();lo,hi=info['dataWindow'];size=[int(hi[0]-lo[0]+1),int(hi[1]-lo[1]+1)]
            raw={key:str(value) for key,value in info.items() if key!='channels'}
        return {'path':str(path),'size':size,'positive':'','negative':'','source':'EXR · 선형 sRGB 가정의 SDR 미리보기. 편집 탭에서 색상 해석을 지정하세요.','raw':raw,'characters':[],'candidates':[],**details({})}
    try:
        with Image.open(path) as im:
            png_trailing = _png_has_trailing_metadata(im) if im.format == 'PNG' else False
            exif = _get_exif_no_decode(im, png_trailing=png_trailing)
            size = _oriented_size(im.size, exif)
            raw = _read_metadata_from_image(im, exif=exif, png_trailing=png_trailing)
            fields = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif.items()}
            try:
                fields.update({ExifTags.TAGS.get(k, str(k)): v for k, v in exif.get_ifd(34665).items()})
            except (KeyError, TypeError):
                pass
            if fields:
                raw['EXIF'] = fields
            user_comment = fields.get('UserComment')
            if isinstance(user_comment, bytes): user_comment = _decode_user_comment(user_comment)
            if isinstance(user_comment, str) and user_comment.strip(): raw.setdefault('UserComment', user_comment)
            for key in ('Description', 'Comment', 'XML:com.adobe.xmp', 'xmp'):
                if key in im.info and key not in raw:
                    raw[key] = im.info[key]
    except UnidentifiedImageError as exc:
        raise ValueError(f'읽을 수 없는 이미지 형식: {path}') from exc
    parsed = details(raw)
    positive, negative, source = extract_prompts(raw, include_char_captions=False, apply_prefix_suffix=False)
    if not positive:
        for field in ('Description', 'ImageDescription'):
            value = raw.get(field) or fields.get(field)
            if isinstance(value, str) and value:
                positive, source = value, '파일 설명 (' + field + ')'
                break
    if not positive and parsed['xmp'].get('description'):
        positive, source = parsed['xmp']['description'], '파일 설명 (XMP dc:description)'
    # Preserve candidates without claiming to know the actual executed branch.
    candidates = []
    graph = raw.get('prompt', {})
    if isinstance(graph, str):
        try:
            graph = json.loads(graph)
        except ValueError:
            graph = {}
    if isinstance(graph, dict):
        for node_id, node in graph.items():
            if isinstance(node, dict):
                inputs = node.get('inputs', {})
                if not isinstance(inputs, dict): continue
                for key, value in inputs.items():
                    if key in ('text', 'text_g', 'text_l', 'positive', 'negative') and isinstance(value, str):
                        candidates.append({'node': node_id, 'type': node.get('class_type'), 'field': key, 'text': value})
    characters = []
    comment = raw.get('Comment') or raw.get('UserComment') or {}
    if isinstance(comment, str):
        try:
            comment = json.loads(comment)
        except ValueError:
            comment = {}
    if isinstance(comment, dict):
        for field in ('v4_prompt', 'v4_negative_prompt'):
            block = comment.get(field, {})
            if isinstance(block, dict):
                caption = block.get('caption', {})
                if isinstance(caption, dict):
                    characters.append({'field': field, 'characters': caption.get('char_captions', [])})
    return {'path': str(path), 'size': size, 'positive': positive, 'negative': negative,
            'source': source or '생성 프롬프트를 확인하지 못했습니다', 'raw': raw,
            'characters': characters, 'candidates': candidates, **parsed}

class Store:
    def __init__(self, root=None):
        self.root = Path(root) if root else data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = connect_db(self.root / 'library.sqlite3', wal=True)
        self.db.executescript(ALL_SCHEMA)
        try:
            self.db.executescript(FTS_SCHEMA)
        except sqlite3.OperationalError:
            pass
        if not has_image_fts(self.db):
            # FTS5 미지원 환경에서는 기존 DB에 남아 있던 FTS 삭제 트리거도 제거해 일반 색인·저장을 보호합니다.
            try:
                self.db.execute('DROP TRIGGER IF EXISTS trg_image_index_meta_ad')
            except sqlite3.OperationalError:
                pass
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version < SCHEMA_VERSION:
            # 소규모 DB는 기동 시 즉시 완료하고, 대규모 DB는 창 표시를 막지 않도록 백그라운드에서 이어서 백필합니다.
            self.backfill_image_index_meta(batch_size=200, max_rows=200)
            self.db.execute(f'PRAGMA user_version = {int(SCHEMA_VERSION)}')
        self._note_search_cache = {}

    def save_asset(self, path, metadata, draft, negative, memo):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO assets VALUES(?,?,?,?,?)', (str(path), json_text(metadata), draft, negative, memo))
            sync_image_fts_extras(self.db, path)

    def state(self,key,value=None):
        if value is not None:
            with self.db:self.db.execute('INSERT OR REPLACE INTO app_state VALUES(?,?)',(key,json_text(value)))
            return value
        row=self.db.execute('SELECT value FROM app_state WHERE key=?',(key,)).fetchone()
        if not row:return None
        try:return json.loads(row[0])
        except ValueError:return None

    def remember_source(self,path,digest):
        with self.db:self.db.execute('INSERT OR REPLACE INTO source_identity VALUES(?,?)',(str(path),digest))

    def asset(self, path):
        return self.db.execute('SELECT draft,negative,memo FROM assets WHERE path=?', (str(path),)).fetchone()

    def save_note(self, title, body, note_id=None, category=None):
        note_id = note_id or uuid.uuid4().hex
        now = datetime.now().isoformat(timespec='seconds')
        encoded = json_text(body)
        prior=self.db.execute('SELECT category,archived FROM note_meta WHERE note_id=?',(note_id,)).fetchone()
        category=normalize_category(category if category is not None else (prior[0] if prior else ''))
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?,?)', (note_id, title, encoded, now))
            self.db.execute('INSERT OR REPLACE INTO note_meta VALUES(?,?,?)',(note_id,category,prior[1] if prior else 0))
            cursor=self.db.execute('INSERT INTO history(note_id,body,updated) VALUES(?,?,?)', (note_id, encoded, now))
            self.db.execute('INSERT INTO history_meta VALUES(?,?,?)',(cursor.lastrowid,title,category))
        return note_id

    def notes(self, query=''):
        return [(r[0],r[1],r[2]) for r in self.note_entries(query)]

    @staticmethod
    def _note_order_clause(sort='updated'):
        if sort == 'name':
            return 'ORDER BY LOWER(n.title) ASC, n.title ASC, n.rowid DESC'
        if sort == 'name_desc':
            return 'ORDER BY LOWER(n.title) DESC, n.title DESC, n.rowid DESC'
        return 'ORDER BY n.updated DESC, n.rowid DESC'

    def note_entries(self, query='', archived=False, sort='updated'):
        order = self._note_order_clause(sort)
        rows = self.db.execute(
            "SELECT n.id,n.title,n.body,COALESCE(m.category,''),COALESCE(m.archived,0) "
            "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id "
            f"WHERE COALESCE(m.archived,0)=? {order}",
            (int(archived),),
        ).fetchall()
        tokens = [tok.casefold() for tok in str(query or '').split() if tok]
        if not tokens:
            return rows
        matched = []
        cache = self._note_search_cache
        for row in rows:
            nid, title, body, cat = row[0], row[1], row[2], row[3]
            cached = cache.get(nid)
            if cached is not None and cached[0] == title and cached[1] == cat and cached[2] == body:
                haystack = cached[3]
            else:
                haystack = note_searchable_text(title, body, cat)
                cache[nid] = (title, cat, body, haystack)
            if all(tok in haystack for tok in tokens):
                matched.append(row)
        return matched

    def note_headers(self, query='', archived=False, sort='updated'):
        """노트 트리 표시용 경량 헤더(id, title, category, archived)만 조회합니다."""
        order = self._note_order_clause(sort)
        tokens = [tok.casefold() for tok in str(query or '').split() if tok]
        if not tokens:
            return self.db.execute(
                "SELECT n.id,n.title,COALESCE(m.category,''),COALESCE(m.archived,0) "
                "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id "
                f"WHERE COALESCE(m.archived,0)=? {order}",
                (int(archived),),
            ).fetchall()
        return [(r[0], r[1], r[3], r[4]) for r in self.note_entries(query, archived, sort=sort)]

    def move_notes_category(self, note_ids, category):
        """여러 노트의 분류(폴더)를 본문·이력·보관 상태를 보존한 채 일괄 변경합니다."""
        target = normalize_category(category)
        if target and target.split('/')[0] == '미분류':
            raise ValueError('"미분류"는 최상위 폴더 이름으로 쓸 수 없습니다.')
        changed = []
        ids = list(dict.fromkeys(nid for nid in note_ids if isinstance(nid, str) and nid))
        if not ids:
            return changed
        with self.db:
            for nid in ids:
                row = self.db.execute(
                    "SELECT COALESCE(m.category,''), COALESCE(m.archived,0) "
                    "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id WHERE n.id=?",
                    (nid,),
                ).fetchone()
                if row is None or row[0] == target:
                    continue
                self.db.execute('INSERT OR REPLACE INTO note_meta VALUES(?,?,?)', (nid, target, row[1]))
                changed.append(nid)
        return changed

    def rename_note_category(self, old_category, new_category, archived=None):
        """지정한 폴더와 모든 하위 폴더의 노트 분류를 새 접두사로 일괄 변경합니다(와일드카드/대소문자 오매칭 없음)."""
        old = normalize_category(old_category)
        new = normalize_category(new_category)
        if not old or not new or old == new:
            return []
        if new.split('/')[0] == '미분류':
            raise ValueError('"미분류"는 최상위 폴더 이름으로 쓸 수 없습니다.')
        prefix = old + '/'
        if archived is None:
            rows = self.db.execute(
                "SELECT n.id, COALESCE(m.category,''), COALESCE(m.archived,0) "
                "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id"
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT n.id, COALESCE(m.category,''), COALESCE(m.archived,0) "
                "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id "
                "WHERE COALESCE(m.archived,0)=?",
                (int(archived),),
            ).fetchall()
        changed = []
        with self.db:
            for nid, cat, arch in rows:
                if cat != old and not cat.startswith(prefix):
                    continue
                updated = new if cat == old else new + cat[len(old):]
                if updated != cat:
                    self.db.execute('INSERT OR REPLACE INTO note_meta VALUES(?,?,?)', (nid, updated, arch))
                    changed.append(nid)
        return changed

    def archive_notes(self, note_ids, archived=True):
        """여러 노트의 보관 상태를 본문·분류를 보존한 채 일괄 변경합니다."""
        ids = list(dict.fromkeys(nid for nid in note_ids if isinstance(nid, str) and nid))
        changed = []
        if not ids:
            return changed
        flag = int(bool(archived))
        with self.db:
            for nid in ids:
                row = self.db.execute(
                    "SELECT COALESCE(m.category,''), COALESCE(m.archived,0) "
                    "FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id WHERE n.id=?",
                    (nid,),
                ).fetchone()
                if row is None or row[1] == flag:
                    continue
                self.db.execute('INSERT OR REPLACE INTO note_meta VALUES(?,?,?)', (nid, row[0], flag))
                changed.append(nid)
        return changed

    def note_categories(self):
        """보관되지 않은 노트에 사용 중인 분류 목록만 중복 없이 조회합니다."""
        return [r[0] for r in self.db.execute(
            "SELECT DISTINCT m.category FROM notes n JOIN note_meta m ON m.note_id=n.id "
            "WHERE m.archived=0 AND m.category<>'' ORDER BY m.category"
        )]

    def note(self,note_id):
        return self.db.execute('SELECT n.id,n.title,n.body,COALESCE(m.category,\'\'),COALESCE(m.archived,0) '
            'FROM notes n LEFT JOIN note_meta m ON n.id=m.note_id WHERE n.id=?',(note_id,)).fetchone()

    def archive_note(self,note_id,archived=True):
        record=self.note(note_id)
        if not record:raise ValueError('노트를 찾을 수 없습니다.')
        with self.db:self.db.execute('INSERT OR REPLACE INTO note_meta VALUES(?,?,?)',(note_id,record[3],int(archived)))

    def revisions(self,note_id):
        return self.db.execute('SELECT h.id,h.updated,h.body,COALESCE(m.title,n.title),COALESCE(m.category,\'\') '
            'FROM history h JOIN notes n ON n.id=h.note_id LEFT JOIN history_meta m ON m.history_id=h.id '
            'WHERE h.note_id=? ORDER BY h.id DESC',(note_id,)).fetchall()

    def restore_revision(self,note_id,revision_id):
        revision=next((r for r in self.revisions(note_id) if r[0]==revision_id),None)
        if revision is None:raise ValueError('이 노트에 속한 버전이 아닙니다.')
        self.save_note(revision[3],json.loads(revision[2]),note_id,revision[4])
        return self.note(note_id)

    def note_import_index(self):
        """Comparable bodies of every stored note (archived included) by (category, title)."""
        index={}
        for title,body,category in self.db.execute('SELECT n.title,n.body,COALESCE(m.category,\'\') FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id'):
            index.setdefault((category,title),[]).append(stored_note_content(body))
        return index

    def stored_note_bodies(self,title,category):
        rows=self.db.execute('SELECT n.body FROM notes n LEFT JOIN note_meta m ON m.note_id=n.id WHERE n.title=? AND COALESCE(m.category,\'\')=?',(title,category))
        return [stored_note_content(body) for (body,) in rows]

    def plan_note_import(self,paths,base=None):
        """Read and classify note JSON files without writing anything."""
        plan={'base':str(base) if base else None,'scanned':0,'import':[],'skipped':[],'failed':[]}
        index=self.note_import_index()
        for path in paths:
            path=Path(path);plan['scanned']+=1
            reason=note_import_exclusion(path,base)
            if reason:plan['skipped'].append({'path':str(path),'kind':'excluded','reason':reason});continue
            try:
                if path.stat().st_size>NOTE_IMPORT_MAX_BYTES:
                    reason=large_non_note_reason(path)
                    if reason:plan['skipped'].append({'path':str(path),'kind':'not_note','reason':reason});continue
                doc=json.loads(path.read_text(encoding='utf-8-sig'))
                reason=note_skip_reason(doc)
                if reason:plan['skipped'].append({'path':str(path),'kind':'not_note','reason':reason});continue
                validate_note(doc)
                title=path.stem;category=doc.get('_studio_category','')
                if not category and base:
                    relative=path.parent.resolve().relative_to(Path(base).resolve())
                    category='' if str(relative)=='.' else relative.as_posix()
                category=normalize_category(category)
                existing=note_import_conflict(index.get((category,title)),doc)
                if existing:plan['skipped'].append({'path':str(path),'title':title,'category':category,**existing});continue
                index.setdefault((category,title),[]).append(note_content(doc))
                plan['import'].append({'path':str(path),'title':title,'category':category,'doc':doc})
            except Exception as exc:plan['failed'].append({'path':str(path),'error':str(exc)})
        return plan

    def apply_note_import(self,plan):
        """Create the planned notes; never replaces a note that appeared since planning."""
        report={'base':plan['base'],'scanned':plan['scanned'],'imported':[],'skipped':list(plan['skipped']),'failed':list(plan['failed'])}
        # One import at a time; each note is checked against the database and inserted in one
        # write transaction, so notes saved meanwhile (editor, another import) are never duplicated.
        with NOTE_IMPORT_LOCK:
            for entry in plan['import']:
                try:
                    self.db.execute('BEGIN IMMEDIATE')
                    try:
                        existing=note_import_conflict(self.stored_note_bodies(entry['title'],entry['category']),entry['doc'])
                        if existing:
                            self.db.rollback()
                            report['skipped'].append({'path':entry['path'],'title':entry['title'],'category':entry['category'],**existing});continue
                        nid=self.save_note(entry['title'],entry['doc'],category=entry['category'])  # commits the transaction
                    except BaseException:
                        if self.db.in_transaction:self.db.rollback()
                        raise
                    report['imported'].append({'path':entry['path'],'id':nid})
                except Exception as exc:report['failed'].append({'path':entry['path'],'error':str(exc)})
        return report

    def import_note_files(self,paths,base=None):
        return self.apply_note_import(self.plan_note_import(paths,base))

    def cache(self, key, scores=None):
        if scores is not None:
            self.db.execute('INSERT OR REPLACE INTO tags VALUES(?,?)', (key, compact_json_text(scores)))
            self.db.commit()
            return scores
        row = self.db.execute('SELECT scores FROM tags WHERE cache_key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def index_image(self, path, stamp, searchable, thumbnail):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO image_index VALUES(?,?,?,?)', (str(path), stamp, searchable, thumbnail))
            sync_image_index_meta(self.db, path, stamp, searchable)

    def needs_image_index_meta_backfill(self):
        """파생 검색 컬럼·FTS5 백필 또는 정합화가 필요한 행이 있는지 커버링 인덱스로 빠르게 확인합니다."""
        if not has_image_index_meta(self.db):
            return False
        if self.db.execute(
            'SELECT 1 FROM image_index i '
            'LEFT JOIN image_index_meta m ON m.path = i.path AND m.stamp IS i.stamp '
            'WHERE m.path IS NULL LIMIT 1'
        ).fetchone() is not None:
            return True
        if has_image_fts(self.db) and self.db.execute(
            'SELECT 1 FROM image_index_meta WHERE fts_dirty <> 0 LIMIT 1'
        ).fetchone() is not None:
            return True
        return self.db.execute(
            'SELECT 1 FROM image_index_meta WHERE path NOT IN (SELECT path FROM image_index) LIMIT 1'
        ).fetchone() is not None

    def backfill_image_index_meta(self, *, batch_size=256, max_rows=None, cancelled=None):
        """기존 image_index 행을 BEGIN IMMEDIATE 배치 단위로 스트리밍 백필·정합화합니다(중단·재개 가능)."""
        if not has_image_index_meta(self.db):
            return 0
        batch_size = max(1, int(batch_size))
        if cancelled and cancelled():
            return 0
        fts_ready = has_image_fts(self.db)
        if self.db.execute(
            'SELECT 1 FROM image_index_meta WHERE path NOT IN (SELECT path FROM image_index) LIMIT 1'
        ).fetchone() is not None:
            with self.db:
                self.db.execute('DELETE FROM image_index_meta WHERE path NOT IN (SELECT path FROM image_index)')
        if fts_ready:
            # FTS 미지원 환경에서 삭제된 행의 잔존 FTS 엔트리를 정리합니다.
            if self.db.execute(
                'SELECT 1 FROM image_fts WHERE rowid NOT IN (SELECT id FROM image_index_meta) LIMIT 1'
            ).fetchone() is not None:
                with self.db:
                    self.db.execute('DELETE FROM image_fts WHERE rowid NOT IN (SELECT id FROM image_index_meta)')
        processed = 0
        last_rowid = 0
        where_extra = '(m.path IS NULL OR m.fts_dirty <> 0)' if fts_ready else 'm.path IS NULL'
        while True:
            if cancelled and cancelled():
                break
            limit = batch_size if max_rows is None else min(batch_size, max_rows - processed)
            if limit <= 0:
                break
            self.db.execute('BEGIN IMMEDIATE')
            try:
                rows = self.db.execute(
                    'SELECT i.rowid, i.path, i.stamp, i.searchable '
                    'FROM image_index i '
                    'LEFT JOIN image_index_meta m ON m.path = i.path AND m.stamp IS i.stamp '
                    f'WHERE i.rowid > ? AND {where_extra} '
                    'ORDER BY i.rowid LIMIT ?',
                    (last_rowid, limit),
                ).fetchall()
                if not rows:
                    self.db.rollback()
                    break
                last_rowid = rows[-1][0]
                paths = [r[1] for r in rows]
                placeholders = ','.join('?' for _ in paths)
                assets_map = {}
                for p, draft, neg, memo in self.db.execute(
                    f'SELECT path, draft, negative, memo FROM assets WHERE path IN ({placeholders})',
                    paths,
                ):
                    assets_map[p] = '\n'.join(v or '' for v in (draft, neg, memo)).casefold()
                tags_map = {}
                for p, st, txt in self.db.execute(
                    f'SELECT path, stamp, text FROM tag_search WHERE path IN ({placeholders})',
                    paths,
                ):
                    tags_map[p] = (st, (txt or '').casefold())
                for _rowid, p, stamp, searchable in rows:
                    work = assets_map.get(p, '')
                    t_entry = tags_map.get(p)
                    tags = t_entry[1] if (t_entry is not None and t_entry[0] == stamp) else ''
                    sync_image_index_meta(self.db, p, stamp, searchable, work=work, tags=tags, fts_available=fts_ready)
                self.db.commit()
            except BaseException:
                if self.db.in_transaction:
                    self.db.rollback()
                raise
            processed += len(rows)
            if len(rows) < limit:
                break
        return processed

    def indexed_images(self):
        return self.db.execute('SELECT path,stamp,searchable,thumbnail FROM image_index WHERE path NOT IN (SELECT path FROM library_hidden) ORDER BY rowid DESC').fetchall()
    def indexed_references(self):
        return self.db.execute('SELECT path,stamp FROM image_index WHERE path NOT IN (SELECT path FROM library_hidden) ORDER BY rowid DESC').fetchall()

    def hidden_paths(self):return {r[0] for r in self.db.execute('SELECT path FROM library_hidden')}
    def hide_paths(self,paths):
        with self.db:self.db.executemany('INSERT OR IGNORE INTO library_hidden VALUES(?)',[(str(p),) for p in paths])
    def reveal_paths(self,paths):
        with self.db:self.db.executemany('DELETE FROM library_hidden WHERE path=?',[(str(p),) for p in paths])
    def search_extras(self,path=None):
        result={}
        where=' WHERE path=?' if path is not None else '';params=(str(path),) if path is not None else ()
        for key,draft,negative,memo in self.db.execute('SELECT path,draft,negative,memo FROM assets'+where,params):
            result[key]={'work':'\n'.join(v or '' for v in (draft,negative,memo))}
        for key,stamp,text in self.db.execute('SELECT path,stamp,text FROM tag_search'+where,params):
            result.setdefault(key,{}).update({'tags':text,'stamp':stamp})
        for key,stamp,text in self.db.execute('SELECT path,stamp,text FROM vlm_search'+where,params):
            result.setdefault(key,{}).update({'vlm':text,'vlm_stamp':stamp})
        return result
    def needs_tag_search(self):
        return self.db.execute('SELECT 1 FROM tag_runs WHERE path NOT IN (SELECT path FROM tag_search) LIMIT 1').fetchone() is not None
    def backfill_tag_search(self):
        rows=self.db.execute('SELECT r.path,r.stamp,t.scores FROM tag_runs r JOIN tags t ON t.cache_key=r.cache_key '
                             'WHERE r.path NOT IN (SELECT path FROM tag_search) ORDER BY r.rowid DESC')
        seen=set()
        with self.db:
            for path,stamp,scores in rows:
                if path in seen:continue
                seen.add(path)
                try:text=searchable_tags(json.loads(scores))
                except (ValueError,TypeError,AttributeError):continue
                self.db.execute('INSERT OR IGNORE INTO tag_search VALUES(?,?,?)',(path,stamp,text))
                sync_image_fts_extras(self.db, path)
        return len(seen)

    def record_tag_run(self, path, model_signature, stamp, key, result):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO tags VALUES(?,?)', (key,compact_json_text(result)))
            self.db.execute('INSERT OR REPLACE INTO tag_runs VALUES(?,?,?,?)', (str(path),model_signature,stamp,key))
            self.db.execute('INSERT OR REPLACE INTO tag_search VALUES(?,?,?)',(str(path),stamp,searchable_tags(result)))
            sync_image_fts_extras(self.db, path)

    def link_tag_run(self, path, model_signature, stamp, key, result):
        """tags 테이블에 이미 캐시된 key가 있을 때 scores 재쓰기를 생략하고 tag_runs·tag_search만 연결합니다."""
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO tag_runs VALUES(?,?,?,?)', (str(path), model_signature, stamp, key))
            self.db.execute('INSERT OR REPLACE INTO tag_search VALUES(?,?,?)', (str(path), stamp, searchable_tags(result)))
            sync_image_fts_extras(self.db, path)

    def ensure_tag_search(self, path, stamp, result):
        """saved_tags 히트 시 tag_search가 이미 같은 텍스트이면 DB 쓰기를 0회로 유지하고, 없거나 다른 모델 결과면 갱신합니다."""
        path_str = str(path)
        expected = searchable_tags(result)
        row = self.db.execute(
            'SELECT text FROM tag_search WHERE path=? AND stamp=?', (path_str, stamp)
        ).fetchone()
        if row is not None and row[0] == expected:
            return False
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO tag_search VALUES(?,?,?)', (path_str, stamp, expected))
            sync_image_fts_extras(self.db, path_str)
        return True

    def saved_tags(self, path, model_signature, stamp):
        row=self.db.execute('SELECT t.scores FROM tag_runs r JOIN tags t ON t.cache_key=r.cache_key '
                            'WHERE r.path=? AND r.model_signature=? AND r.stamp=?',
                            (str(path),model_signature,stamp)).fetchone()
        return json.loads(row[0]) if row else None

    def vlm_cache(self, cache_key):
        row = self.db.execute('SELECT result FROM vlm_cache WHERE cache_key=?', (str(cache_key),)).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row[0])
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def record_vlm_run(self, path, scope_key, stamp, cache_key, result, *, update_search=True):
        now = datetime.now().isoformat(timespec='seconds')
        path_str = str(path)
        items = result.get('items') if isinstance(result, dict) else []
        vlm_text = '\n'.join(
            str(it.get('text', '')).strip()
            for it in (items or ())
            if isinstance(it, dict) and str(it.get('text', '')).strip()
        ).casefold()
        with self.db:
            self.db.execute(
                'INSERT OR REPLACE INTO vlm_cache(cache_key, result, updated) VALUES(?,?,?)',
                (str(cache_key), compact_json_text(result), now),
            )
            self.db.execute(
                'INSERT OR REPLACE INTO vlm_runs(path, scope_key, stamp, cache_key, updated) VALUES(?,?,?,?,?)',
                (path_str, str(scope_key), str(stamp), str(cache_key), now),
            )
            if update_search:
                self.db.execute(
                    'INSERT OR REPLACE INTO vlm_search(path, stamp, text) VALUES(?,?,?)',
                    (path_str, str(stamp), vlm_text),
                )
                sync_image_fts_extras(self.db, path_str)

    def saved_vlm_run(self, path, scope_key, stamp):
        row = self.db.execute(
            'SELECT c.result FROM vlm_runs r JOIN vlm_cache c ON c.cache_key=r.cache_key '
            'WHERE r.path=? AND r.scope_key=? AND r.stamp=?',
            (str(path), str(scope_key), str(stamp)),
        ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row[0])
            return data if isinstance(data, dict) else None
        except ValueError:
            return None

    def clear_vlm_cache(self):
        with self.db:
            count = self.db.execute('SELECT count(*) FROM vlm_cache').fetchone()[0]
            self.db.execute('DELETE FROM vlm_cache')
            self.db.execute('DELETE FROM vlm_runs')
            self.db.execute('DELETE FROM vlm_search')
        return int(count)

def file_stamp(path):
    st=Path(path).stat()
    return f'{st.st_mtime_ns}:{st.st_size}'

FTS_MAX_EXTRA_CHARS = 16384
_FTS_COLUMNS = frozenset({'filename', 'positive', 'negative', 'source', 'models', 'work', 'tags', 'extra'})
_SQLITE_INT64_MIN = -(1 << 63)
_SQLITE_INT64_MAX = (1 << 63) - 1


def parse_stamp_mtime_ns(stamp):
    """stamp 문자열('mtime_ns:size')에서 SQLite 64비트 정수 범위의 mtime_ns를 추출하고, 불가 시 None을 반환합니다."""
    if not isinstance(stamp, str) or ':' not in stamp:
        return None
    try:
        value = int(stamp.split(':', 1)[0])
    except ValueError:
        return None
    if not (_SQLITE_INT64_MIN <= value <= _SQLITE_INT64_MAX):
        return None
    return value


def has_image_index_meta(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_index_meta'"
    ).fetchone() is not None


def has_image_fts(db):
    """현재 SQLite 연결에서 image_fts(FTS5/trigram)를 실제로 읽고 쓸 수 있는지 확인합니다."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_fts'"
    ).fetchone() is None:
        return False
    try:
        db.execute('SELECT rowid FROM image_fts LIMIT 0')
        return True
    except sqlite3.OperationalError:
        return False


def fts_match_query(words, column=None):
    """FTS5 trigram용 안전 MATCH 쿼리를 생성합니다(3글자 이상 토큰만 사용, NUL 문자 제외)."""
    col_expr = None
    if isinstance(column, (tuple, list, set, frozenset)):
        cols = [c for c in column if c in _FTS_COLUMNS]
        if len(cols) != len(column) or not cols:
            raise ValueError(f'알 수 없는 FTS 컬럼: {column}')
        col_expr = '{' + ' '.join(cols) + '}'
    elif column is not None:
        if column not in _FTS_COLUMNS:
            raise ValueError(f'알 수 없는 FTS 컬럼: {column}')
        col_expr = column
    terms = []
    for word in words:
        if not isinstance(word, str) or len(word) < 3 or '\x00' in word:
            continue
        escaped = '"' + word.replace('"', '""') + '"'
        terms.append(f'{col_expr} : {escaped}' if col_expr else escaped)
    return ' AND '.join(terms)


def extract_index_meta(path, stamp, searchable):
    """image_index 행에서 JSON 1회 파싱으로 파생 검색 컬럼·FTS5 필드를 추출합니다."""
    from .discovery import generated_date
    from .organize import field, metadata_record

    record = metadata_record(searchable)
    filename = str(path).replace('\\', '/').rsplit('/', 1)[-1].casefold()
    positive = field(record, 'positive')
    negative = field(record, 'negative')
    source = field(record, 'source')
    models = field(record, 'models')
    raw_pixels = field(record, 'pixels')
    pixels = int(raw_pixels) if isinstance(raw_pixels, (int, float)) and raw_pixels > 0 else 0
    aspect = field(record, 'aspect')
    gen_date = generated_date(record) or ''
    mtime_ns = parse_stamp_mtime_ns(stamp)
    searchable_cf = (searchable or '').casefold() if isinstance(searchable, str) else ''
    has_full_fts = 1 if len(searchable_cf) <= FTS_MAX_EXTRA_CHARS else 0
    extra = searchable_cf if has_full_fts else ''
    return {
        'filename': filename,
        'positive': positive,
        'negative': negative,
        'source': source,
        'models': models,
        'pixels': pixels,
        'aspect': aspect,
        'generated_date': gen_date,
        'mtime_ns': mtime_ns,
        'has_full_fts': has_full_fts,
        'extra': extra,
    }


def _load_fts_extras(db, path, stamp):
    asset_row = db.execute(
        'SELECT draft, negative, memo FROM assets WHERE path=?', (path,)
    ).fetchone()
    work = '\n'.join(v or '' for v in asset_row).casefold() if asset_row else ''
    if stamp is None:
        tag_row = None
    else:
        tag_row = db.execute(
            'SELECT text FROM tag_search WHERE path=? AND stamp=?', (path, stamp)
        ).fetchone()
    tags = (tag_row[0] or '').casefold() if tag_row else ''
    return work, tags


def sync_image_index_meta(db, path, stamp, searchable, *, work=None, tags=None, fts_available=None):
    """image_index 행의 파생 메타(image_index_meta)와 FTS5(image_fts)를 동기화합니다."""
    if not has_image_index_meta(db):
        return
    path_str = str(path)
    meta = extract_index_meta(path_str, stamp, searchable)
    fts_ready = has_image_fts(db) if fts_available is None else bool(fts_available)
    # FTS를 쓸 수 없는 환경에서 저장한 메타는 fts_dirty=1로 남겨, FTS 지원 환경 전환 시 자동 백필·폴백되도록 합니다.
    dirty_flag = 0 if fts_ready else 1
    db.execute(
        'INSERT INTO image_index_meta('
        'path, stamp, filename, positive, negative, source, models, '
        'pixels, aspect, generated_date, mtime_ns, has_full_fts, fts_dirty'
        ') VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) '
        'ON CONFLICT(path) DO UPDATE SET '
        'stamp=excluded.stamp, filename=excluded.filename, positive=excluded.positive, '
        'negative=excluded.negative, source=excluded.source, models=excluded.models, '
        'pixels=excluded.pixels, aspect=excluded.aspect, generated_date=excluded.generated_date, '
        'mtime_ns=excluded.mtime_ns, has_full_fts=excluded.has_full_fts, fts_dirty=excluded.fts_dirty',
        (
            path_str, stamp, meta['filename'], meta['positive'], meta['negative'],
            meta['source'], meta['models'], meta['pixels'], meta['aspect'],
            meta['generated_date'], meta['mtime_ns'], meta['has_full_fts'], dirty_flag,
        ),
    )
    if not fts_ready:
        return
    if work is None or tags is None:
        loaded_work, loaded_tags = _load_fts_extras(db, path_str, stamp)
        if work is None:
            work = loaded_work
        if tags is None:
            tags = loaded_tags
    row = db.execute('SELECT id FROM image_index_meta WHERE path=?', (path_str,)).fetchone()
    if row is None:
        return
    row_id = row[0]
    db.execute('DELETE FROM image_fts WHERE rowid=?', (row_id,))
    db.execute(
        'INSERT INTO image_fts(rowid, filename, positive, negative, source, models, work, tags, extra) '
        'VALUES(?,?,?,?,?,?,?,?,?)',
        (
            row_id, meta['filename'], meta['positive'], meta['negative'],
            meta['source'], meta['models'], work, tags, meta['extra'],
        ),
    )


def sync_image_fts_extras(db, path):
    """assets 또는 tag_search 변경을 image_fts에 반영합니다(image_index_meta 최신 행만)."""
    if not has_image_index_meta(db) or not has_image_fts(db):
        return False
    path_str = str(path)
    row = db.execute(
        'SELECT m.id, m.stamp, i.stamp '
        'FROM image_index_meta m JOIN image_index i ON i.path = m.path '
        'WHERE m.path = ?',
        (path_str,),
    ).fetchone()
    if row is None or row[1] != row[2]:
        return False
    row_id, stamp = row[0], row[1]
    if db.execute('SELECT 1 FROM image_fts WHERE rowid=?', (row_id,)).fetchone() is None:
        return False
    work, tags = _load_fts_extras(db, path_str, stamp)
    db.execute('UPDATE image_fts SET work=?, tags=? WHERE rowid=?', (work, tags, row_id))
    db.execute('UPDATE image_index_meta SET fts_dirty=0 WHERE id=?', (row_id,))
    return True

def searchable_tags(result):
    names=[]
    for item in result.get('scores',[]):
        if item.get('category')==9:continue
        threshold=.75 if item.get('category')==4 else .35
        if item.get('score',0)>=threshold and isinstance(item.get('tag'),str):
            names.extend((item['tag'],item['tag'].replace('_',' ')))
    return '\n'.join(names).casefold()

def normalize_category(category):
    return '/'.join(p.strip() for p in str(category).replace('\\','/').split('/') if p.strip() and p.strip() not in ('.','..'))

_NOTE_SEARCH_SKIP_KEYS = frozenset({'schema', 'ui', 'source', '_studio_category', '_studio_image_transfers'})

def note_searchable_text(title, body, category=''):
    """노트 검색용 텍스트를 생성합니다. JSON 키·내부 메타 키를 제외하고 사용자 본문·필드 값만 수집합니다."""
    parts = [str(title or ''), str(category or '')]
    doc = body
    if isinstance(body, str):
        try:
            doc = json.loads(body)
        except ValueError:
            parts.append(body)
            doc = None

    def collect(value, include_bool=False):
        if isinstance(value, str):
            if value:
                parts.append(value)
        elif value is None:
            return
        elif isinstance(value, bool):
            if include_bool:
                parts.append('true' if value else 'false')
        elif isinstance(value, (int, float)):
            parts.append(str(value))
        elif isinstance(value, list):
            for item in value:
                collect(item, include_bool=include_bool)
        elif isinstance(value, dict):
            for v in value.values():
                collect(v, include_bool=include_bool)

    if isinstance(doc, dict):
        for key, value in doc.items():
            if key in _NOTE_SEARCH_SKIP_KEYS:
                continue
            if key == 'loras' and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        for lkey, lval in item.items():
                            if lkey == 'enabled':
                                continue
                            collect(lval, include_bool=False)
                    else:
                        collect(item, include_bool=False)
                continue
            if key == 'params' and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        for pkey, pval in item.items():
                            if pkey == 'enabled':
                                continue
                            collect(pval, include_bool=(pkey == 'value'))
                    else:
                        collect(item, include_bool=False)
                continue
            collect(value, include_bool=False)
    elif doc is not None:
        collect(doc, include_bool=False)
    return '\n'.join(parts).casefold()

def validate_note(doc):
    if not isinstance(doc,dict):raise ValueError('노트는 JSON 객체여야 합니다.')
    for key in ('prompt','negative','notes','_studio_category'):
        if key in doc and not isinstance(doc[key],str):raise ValueError(f'{key} 필드는 문자열이어야 합니다.')
    return doc

# BMK notes (ComfyUI bmk_notes and this app's export) carry prompt/negative/notes text,
# usually with loras/params/ui. Anything else found in a scanned folder is not imported.
NOTE_TEXT_FIELDS=('prompt','negative','notes')
NOTE_MARKER_FIELDS=('loras','params','ui','_studio_category','_studio_image_transfers')
NOTE_APP_FIELDS=('schema','source')
NOTE_IMPORT_CONFIRM=200
NOTE_IMPORT_MAX_BYTES=1024*1024  # real notes are a few KB (largest seen ~30 KB); bounds memory of a plan
NOTE_IMPORT_LOCK=threading.Lock()
NOTE_SAME='같은 분류·제목에 내용이 같은 노트가 이미 있음'
NOTE_CONFLICT='같은 분류·제목의 노트가 있지만 내용이 다름 · 기존 노트를 덮어쓰지 않음'

def note_json_files(folder):
    return sorted(Path(folder).rglob('*.json'))

def note_import_exclusion(path,base=None):
    """Why a file is never read as a note: BMK folder settings and the folder's trash."""
    path=Path(path)
    if path.name.casefold().startswith('.bmk_'):return 'BMK 노트 폴더 설정 파일 (.bmk_*)'
    if base is None:return None
    try:parts=path.parent.relative_to(base).parts
    except ValueError:
        try:parts=path.parent.resolve().relative_to(Path(base).resolve()).parts
        except ValueError:parts=()
    if any(part.casefold()=='.trash' for part in parts):return '휴지통 폴더 (.trash)'
    return None

_COMFY_NODE_ID=re.compile(r'^\d+(?::\d+)*$')
_JSON_STRUCT=re.compile(r'["{}\[\]:,]')
_JSON_STR_END=re.compile(r'\\.|"',re.DOTALL)

def _is_comfy_api_node(value):
    return isinstance(value,dict) and isinstance(value.get('class_type'),str) and isinstance(value.get('inputs'),dict)

_NOTE_STRING_FIELDS=('prompt','negative','notes','_studio_category')

def _scan_top_level_json_keys(path):
    """Stream top-level keys and value-kind hints of a large JSON object without loading values into memory."""
    keys=set();text_str_keys=set();invalid_str_keys=[];nodes_is_list=False;depth=0;in_str=False;expect_key=False;capturing_key=False
    key_parts=[];key_len=0;last_key=None;expect_value_for=None;started=False;carry=''
    with open(path,'r',encoding='utf-8-sig') as handle:
        while True:
            chunk=handle.read(65536)
            if not chunk:break
            buf=carry+chunk;carry='';pos=0;end=len(buf)
            while pos<end:
                if in_str:
                    match=_JSON_STR_END.search(buf,pos)
                    if match is None:
                        if buf[-1]=='\\':segment=buf[pos:-1];carry='\\'
                        else:segment=buf[pos:]
                        if capturing_key:
                            key_len+=len(segment)
                            if key_len<=256:key_parts.append(segment)
                            else:capturing_key=False
                        pos=end;continue
                    token=match.group(0)
                    if token=='"':
                        if capturing_key:
                            segment=buf[pos:match.start()];key_len+=len(segment)
                            if key_len<=256:
                                key_parts.append(segment)
                                try:last_key=json.loads('"'+''.join(key_parts)+'"')
                                except ValueError:last_key=None
                                if last_key is not None:keys.add(last_key)
                            capturing_key=False
                        in_str=False;pos=match.end()
                    else:
                        if capturing_key:
                            segment=buf[pos:match.end()];key_len+=len(segment)
                            if key_len<=256:key_parts.append(segment)
                            else:capturing_key=False
                        pos=match.end()
                    continue
                if not started:
                    stripped=buf[pos:].lstrip()
                    if not stripped:pos=end;continue
                    pos=end-len(stripped)
                    if buf[pos]!='{':return None,set(),[],False
                    started=True;depth=1;expect_key=True;pos+=1;continue
                if expect_value_for is not None:
                    stripped=buf[pos:].lstrip()
                    if not stripped:pos=end;continue
                    pos=end-len(stripped)
                    first_ch=buf[pos]
                    if expect_value_for=='nodes' and first_ch=='[':nodes_is_list=True
                    elif expect_value_for in _NOTE_STRING_FIELDS:
                        if first_ch=='"':
                            if expect_value_for in NOTE_TEXT_FIELDS:text_str_keys.add(expect_value_for)
                        else:
                            if expect_value_for not in invalid_str_keys:invalid_str_keys.append(expect_value_for)
                    expect_value_for=None
                match=_JSON_STRUCT.search(buf,pos)
                if match is None:pos=end;continue
                ch=match.group(0);pos=match.end()
                if ch=='"':
                    in_str=True
                    if depth==1 and expect_key:capturing_key=True;key_parts=[];key_len=0;last_key=None
                elif ch in ('{','['):depth+=1
                elif ch in ('}',']'):
                    depth-=1
                    if depth==0:return keys,text_str_keys,invalid_str_keys,nodes_is_list
                    if depth<0:return None,set(),[],False
                elif ch==':' and depth==1:
                    expect_key=False
                    if last_key=='nodes' or last_key in _NOTE_STRING_FIELDS:expect_value_for=last_key
                elif ch==',' and depth==1:
                    expect_key=True;last_key=None;expect_value_for=None
    return (keys,text_str_keys,invalid_str_keys,nodes_is_list) if started else (None,set(),[],False)

def large_non_note_reason(path):
    """For files over NOTE_IMPORT_MAX_BYTES, skip non-BMK JSON without loading values into memory."""
    reason='BMK 노트로 보기에 너무 큰 파일 (1MB 초과)'
    try:keys,text_str_keys,invalid_str_keys,nodes_is_list=_scan_top_level_json_keys(path)
    except UnicodeDecodeError:return reason
    if keys is None or (nodes_is_list and 'links' in keys):return reason
    if not text_str_keys:return reason
    if sum(key in keys for key in NOTE_TEXT_FIELDS)<2 and not any(key in keys for key in NOTE_MARKER_FIELDS):return reason
    if invalid_str_keys:raise ValueError(f'{invalid_str_keys[0]} 필드는 문자열이어야 합니다.')
    return None

def canonical_json(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str)

def note_skip_reason(doc):
    """Why parsed JSON is not a BMK note (workflow, API prompt, other data), or None."""
    if not isinstance(doc,dict):return 'JSON 객체가 아님'
    if isinstance(doc.get('nodes'),list) and 'links' in doc:return 'ComfyUI 워크플로'
    has_note_text=any(isinstance(doc.get(key),str) for key in NOTE_TEXT_FIELDS)
    has_note_shape=has_note_text and (sum(key in doc for key in NOTE_TEXT_FIELDS)>=2 or any(key in doc for key in NOTE_MARKER_FIELDS))
    if any(_COMFY_NODE_ID.match(str(key)) and _is_comfy_api_node(value) for key,value in doc.items()):return 'ComfyUI API 프롬프트'
    if not has_note_shape and any(_is_comfy_api_node(value) for value in doc.values()):return 'ComfyUI API 프롬프트'
    if not has_note_text:return 'BMK 노트 필드(prompt·negative·notes) 없음'
    # A lone "prompt"/"notes" string is common in settings and bot data; a note has more of its fields.
    if not has_note_shape:return 'BMK 노트 형식이 아님 (노트 필드 하나만 있음)'
    return None

def note_content(doc):
    """Note body compared on re-import; _studio_category only routes the note to a folder."""
    return {key:value for key,value in doc.items() if key!='_studio_category'}

def same_note(doc,body):
    """Whether a stored body matches the file; keys the editor adds on save (schema, source) count only when the file has them."""
    if not isinstance(body,dict) or not isinstance(doc,dict):return False
    content=note_content(doc)
    comparable={key:value for key,value in body.items() if key in content or key not in NOTE_APP_FIELDS}
    return canonical_json(comparable)==canonical_json(content)

def stored_note_content(body):
    try:return note_content(json.loads(body))
    except (ValueError,TypeError,AttributeError):return None

def note_import_conflict(bodies,doc):
    """Same or changed note for the stored bodies with the file's folder and title, or None."""
    if not bodies:return None
    if any(same_note(doc,body) for body in bodies):return {'kind':'same','reason':NOTE_SAME}
    return {'kind':'conflict','reason':NOTE_CONFLICT}

def note_import_question(plan):
    from collections import Counter
    # Full folder paths make a too-high import root visible (e.g. "ComfyUI/user/default/bmk_notes/캐릭터").
    folders=Counter(entry['category'] or '(최상위)' for entry in plan['import'])
    lines=['폴더: '+plan['base'] if plan['base'] else f"선택한 파일 {plan['scanned']:,}개",
           f"JSON 파일 {plan['scanned']:,}개를 확인했습니다.",
           f"새로 가져올 노트: {len(plan['import']):,}개",
           f"건너뜀: {len(plan['skipped']):,}개 / 실패: {len(plan['failed']):,}개",
           '노트 폴더: '+', '.join(f'{name} {count:,}개' for name,count in folders.most_common(5))+(f' 외 {len(folders)-5:,}곳' if len(folders)>5 else ''),
           '','원본 JSON 파일은 바꾸지 않고 앱의 노트 목록에 새 노트로 복사합니다. 가져올까요?']
    return '\n'.join(lines)

def note_import_summary(report,limit=50):
    """(status line, message, details) for a finished import report."""
    from collections import Counter
    status=f"노트 가져오기: 성공 {len(report['imported']):,}개 / 건너뜀 {len(report['skipped']):,}개 / 실패 {len(report['failed']):,}개"
    lines=(['폴더: '+report['base']] if report.get('base') else [])+[status]
    reasons=Counter(item['reason'] for item in report['skipped'])
    lines+=[f'· 건너뜀 {count:,}개: {reason}' for reason,count in reasons.most_common()]
    if any(item['kind']=='conflict' for item in report['skipped']):lines.append('내용이 다른 노트는 기존 노트와 이력을 그대로 두었습니다. 아래 파일 목록에서 확인하세요.')
    details=[]
    def shown(path):
        if not report.get('base'):return path
        try:return str(Path(path).relative_to(report['base']))
        except ValueError:return path
    def section(title,rows):
        if not rows:return
        details.extend(['',f'[{title}] {len(rows):,}개']+rows[:limit]+([f'… 외 {len(rows)-limit:,}개'] if len(rows)>limit else []))
    section('실패',[f"{shown(item['path'])}: {item['error']}" for item in report['failed']])
    section('내용이 달라 건너뜀',[f"{shown(item['path'])} → {item['category'] or '(최상위)'} / {item['title']}" for item in report['skipped'] if item['kind']=='conflict'])
    for reason,_ in reasons.most_common():
        if reason!=NOTE_CONFLICT:section('건너뜀 · '+reason,[shown(item['path']) for item in report['skipped'] if item['reason']==reason])
    return status,'\n'.join(lines),'\n'.join(details).strip()

def unique_path(folder, stem, suffix='.png'):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (stem + suffix)
    i = 2
    while path.exists():
        path = folder / f'{stem}_{i}{suffix}'
        i += 1
    return path

_EXPORT_FORMATS = {
    'PNG': ('PNG', '.png'),
    'WEBP': ('WEBP', '.webp'),
    'JPEG': ('JPEG', '.jpg'),
    'JPG': ('JPEG', '.jpg'),
}


def normalize_export_format(fmt=None, path=None):
    """내보내기 포맷과 표준 확장자를 정규화합니다(PNG/WEBP/JPEG)."""
    if fmt:
        key = str(fmt).strip().upper()
        if key in _EXPORT_FORMATS:
            return _EXPORT_FORMATS[key]
        raise ValueError(f'지원하지 않는 내보내기 포맷입니다: {fmt}')
    if path is not None:
        ext = Path(path).suffix.lower()
        if ext == '.webp':
            return ('WEBP', '.webp')
        if ext in ('.jpg', '.jpeg'):
            return ('JPEG', '.jpg')
    return ('PNG', '.png')


def save_derived(image, destination, record, *, image_format=None, quality=92, lossless=False):
    fmt, default_ext = normalize_export_format(image_format, destination if image_format is None else None)
    quality = max(1, min(100, int(quality)))
    destination = Path(destination)
    if fmt == 'PNG' and destination.suffix.lower() != '.png':
        destination = destination.with_suffix('.png')
    elif fmt == 'WEBP' and destination.suffix.lower() != '.webp':
        destination = destination.with_suffix('.webp')
    elif fmt == 'JPEG' and destination.suffix.lower() not in ('.jpg', '.jpeg'):
        destination = destination.with_suffix(default_ext)
    to_save = image
    save_kwargs = {'format': fmt}
    icc = image.info.get('icc_profile') if isinstance(getattr(image, 'info', None), dict) else None
    if isinstance(icc, (bytes, bytearray)) and len(icc) >= 20 and bytes(icc[16:20]) == b'RGB ':
        save_kwargs['icc_profile'] = bytes(icc)
    elif icc is not None:
        # 비-RGB(CMYK/Gray 등) ICC가 Pillow 저장 시 image.info에서 자동 승계되지 않도록 명시적으로 제거합니다.
        save_kwargs['icc_profile'] = None
    if fmt == 'WEBP':
        save_kwargs['quality'] = quality
        if lossless:
            save_kwargs['lossless'] = True
            save_kwargs['exact'] = True
        else:
            save_kwargs['method'] = 4
    elif fmt == 'JPEG':
        from PIL import Image
        if to_save.mode in ('RGBA', 'LA', 'PA') or ('transparency' in getattr(to_save, 'info', {})):
            rgba = to_save.convert('RGBA')
            bg = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
            bg.alpha_composite(rgba)
            to_save = bg.convert('RGB')
        elif to_save.mode != 'RGB':
            to_save = to_save.convert('RGB')
        save_kwargs['quality'] = quality
        save_kwargs['subsampling'] = 0 if quality >= 90 else 2
        save_kwargs['optimize'] = True
    out_record = dict(record) if isinstance(record, dict) else record
    if isinstance(out_record, dict) and fmt != 'PNG':
        out_record.setdefault('export_format', fmt)
        out_record.setdefault('export_quality', quality)
        if fmt == 'WEBP':
            out_record.setdefault('export_lossless', bool(lossless))
    base=destination;counter=1
    while True:
        sidecar=Path(str(destination)+'.bmk.json')
        if destination.exists() or sidecar.exists():
            counter+=1;destination=base.with_name(f'{base.stem}_{counter}{base.suffix}');continue
        try:output=destination.open('xb')
        except FileExistsError:continue
        try:
            try:metadata=sidecar.open('x',encoding='utf-8')
            except FileExistsError:
                output.close();destination.unlink();continue
            try:
                with output,metadata:
                    to_save.save(output,**save_kwargs);metadata.write(json_text(out_record))
            except Exception:
                destination.unlink(missing_ok=True);sidecar.unlink(missing_ok=True);raise
        except Exception:
            output.close();destination.unlink(missing_ok=True);raise
        return destination

def crop_image(image, box, rotation=0):
    rotated = image.rotate(-rotation, expand=True)
    x, y, w, h = map(int, box)
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > rotated.width or y+h > rotated.height:
        raise ValueError('크롭 영역이 이미지 범위를 벗어납니다.')
    return rotated.crop((x, y, x+w, y+h))

def stitch_image(original, edited, box, rotation=0, feather=24, mask=None, offset=(0,0), angle=0, scale=1):
    import numpy as np
    from PIL import Image
    if not all(math.isfinite(float(v)) for v in (*offset,angle,scale)) or not .1<=scale<=4:
        raise ValueError('위치/각도는 유한한 값, 배율은 0.1~4여야 합니다.')
    base = original.convert('RGBA').rotate(-rotation, expand=True)
    x, y, w, h = map(int, box)
    crop_image(original, box, rotation)  # Validate geometry before modifying anything.
    scaled=(max(1,round(w*scale)),max(1,round(h*scale)))
    radians=math.radians(angle)
    bound_w=math.ceil(abs(scaled[0]*math.cos(radians))+abs(scaled[1]*math.sin(radians)))+2
    bound_h=math.ceil(abs(scaled[0]*math.sin(radians))+abs(scaled[1]*math.cos(radians)))+2
    if w*h>64_000_000 or bound_w*bound_h>64_000_000:raise ValueError('합성 패치가 64 MP 제한을 초과합니다.')
    patch = edited.convert('RGBA').resize((w,h), Image.Resampling.LANCZOS)
    yy, xx = np.mgrid[:h,:w]
    ramp = np.ones((h,w), dtype=np.float32)
    if feather > 0:
        distances = []
        if x > 0: distances.append(xx+1)
        if y > 0: distances.append(yy+1)
        if x+w < base.width: distances.append(w-xx)
        if y+h < base.height: distances.append(h-yy)
        for d in distances:
            ramp = np.minimum(ramp, d/feather)
    alpha = np.asarray(patch.getchannel('A'), dtype=np.float32)*ramp
    if mask is not None:
        alpha*=np.asarray(mask.convert('L').resize((w,h),Image.Resampling.BILINEAR),dtype=np.float32)/255
    patch.putalpha(Image.fromarray(np.uint8(np.clip(alpha,0,255))))
    if scale!=1:patch=patch.resize(scaled,Image.Resampling.LANCZOS)
    if angle%360:patch=patch.rotate(-angle,Image.Resampling.BICUBIC,expand=True)
    left=round(x+offset[0]+(w-patch.width)/2);top=round(y+offset[1]+(h-patch.height)/2)
    right=min(base.width,left+patch.width);bottom=min(base.height,top+patch.height)
    clipped_left=max(0,left);clipped_top=max(0,top)
    if right>clipped_left and bottom>clipped_top:
        visible=patch.crop((clipped_left-left,clipped_top-top,right-left,bottom-top))
        base.alpha_composite(visible,(clipped_left,clipped_top))
    return base.rotate(rotation, expand=True)

def low_frequency(a, levels):
    import numpy as np
    a = a.copy()
    for i in range(levels):
        r = 2**i
        for axis in (0,1):
            pads = [(0,0)]*3
            pads[axis] = (r,r)
            p = np.pad(a, pads, mode='edge')
            n = a.shape[axis]
            def part(start):
                slices = [slice(None)]*3
                slices[axis] = slice(start,start+n)
                return p[tuple(slices)]
            a = (part(0)+2*part(r)+part(2*r))*.25
    return a

def tone_delta(content, reference, levels=5, luminance=False):
    import numpy as np
    from PIL import Image
    a = np.asarray(content.convert('RGB'), dtype=np.float32)/255
    b = np.asarray(reference.convert('RGB').resize(content.size, Image.Resampling.BICUBIC), dtype=np.float32)/255
    if luminance:
        weights = np.array([.2126,.7152,.0722], dtype=np.float32)
        delta = low_frequency((b@weights)[...,None],levels)-low_frequency((a@weights)[...,None],levels)
    else:
        delta = low_frequency(b,levels)-low_frequency(a,levels)
    return delta

def apply_tone_delta(content,delta,strength):
    import numpy as np
    from PIL import Image
    a=np.asarray(content.convert('RGB'),dtype=np.float32)/255
    result = Image.fromarray(np.uint8(np.rint(np.clip(a+strength*delta,0,1)*255))).convert('RGBA')
    result.putalpha(content.convert('RGBA').getchannel('A'))
    if content.info.get('icc_profile'):result.info['icc_profile']=content.info['icc_profile']
    return result

def tone_restore(content,reference,strength=.8,levels=5,luminance=False):
    return apply_tone_delta(content,tone_delta(content,reference,levels,luminance),strength)

def resize_image(image,width,height,mode='contain',background='white'):
    from PIL import Image, ImageOps
    width,height=int(width),int(height)
    if min(width,height)<1 or width*height>64_000_000:raise ValueError('출력은 양수 크기, 최대 6,400만 픽셀까지 지원합니다.')
    image=image.convert('RGBA')
    if mode=='stretch':return image.resize((width,height),Image.Resampling.LANCZOS)
    if mode=='cover':return ImageOps.fit(image,(width,height),method=Image.Resampling.LANCZOS)
    if mode!='contain':raise ValueError('지원하지 않는 리사이즈 방식입니다.')
    scale=min(width/image.width,height/image.height)
    scaled=image.resize((max(1,round(image.width*scale)),max(1,round(image.height*scale))),Image.Resampling.LANCZOS)
    canvas=Image.new('RGBA',(width,height),(0,0,0,0) if background=='transparent' else background)
    canvas.alpha_composite(scaled,((width-scaled.width)//2,(height-scaled.height)//2))
    return canvas
