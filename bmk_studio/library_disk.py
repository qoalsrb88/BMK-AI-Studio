"""Bounded thumbnail pages and worker-side SQL search over persisted metadata."""
import sqlite3
from contextlib import closing
from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import QThread,Signal
from .core import connect_db, fts_match_query, has_image_fts, has_image_index_meta

def _mtime_date_from_meta(mtime_ns, stamp):
    from datetime import datetime
    if mtime_ns is not None:
        try:
            return datetime.fromtimestamp(mtime_ns / 1e9).strftime('%Y-%m-%d')
        except (ValueError, TypeError, OverflowError, OSError):
            return ''
    if isinstance(stamp, str) and ':' in stamp:
        try:
            return datetime.fromtimestamp(int(stamp.split(':', 1)[0]) / 1e9).strftime('%Y-%m-%d')
        except (ValueError, TypeError, OverflowError, OSError):
            return ''
    return ''

def _stamp_ge_ns(stamp, cutoff_ns):
    if not isinstance(stamp, str) or ':' not in stamp:
        return 0
    try:
        return 1 if int(stamp.split(':', 1)[0]) >= cutoff_ns else 0
    except ValueError:
        return 0

class ThumbnailPages:
    def __init__(self,database,page_size=64,max_pages=8):
        self.database=database;self.page_size=page_size;self.max_pages=max_pages;self.pages=OrderedDict();self.reads=0
        self._path_page={}
    def clear(self):
        self.pages.clear();self._path_page.clear()
    def put_if_loaded(self,path,blob):
        page=self._path_page.get(path)
        if page is not None:
            entries=self.pages.get(page)
            if entries is not None and path in entries:
                entries[path]=blob
    def get(self,path):
        # 캐시 히트 시 SQLite 재연결 없이 메모리 페이지에서 즉시 반환합니다.
        page=self._path_page.get(path)
        if page is not None:
            entries=self.pages.get(page)
            if entries is not None and path in entries:
                self.pages.move_to_end(page)
                return entries[path]
            self._path_page.pop(path,None)
        # Lightweight path lookups remain indexed; only the containing blob page is read.
        if not self.database or not Path(self.database).is_file():return b''
        with closing(connect_db(self.database,wal=False)) as db:
            row=db.execute('SELECT rowid FROM image_index WHERE path=?',(path,)).fetchone()
            if row is None:return b''
            page=row[0]//self.page_size
            if page not in self.pages:
                start=page*self.page_size
                entries={p:blob for p,blob in db.execute('SELECT path,thumbnail FROM image_index WHERE rowid>=? AND rowid<?',(start,start+self.page_size))}
                self.pages[page]=entries
                for p in entries:self._path_page[p]=page
                self.reads+=1
                while len(self.pages)>self.max_pages:
                    evicted_page,evicted=self.pages.popitem(last=False)
                    for p in evicted:
                        if self._path_page.get(p)==evicted_page:self._path_page.pop(p,None)
            self.pages.move_to_end(page)
            return self.pages[page].get(path,b'')

class SearchJob(QThread):
    result=Signal(object);failed=Signal(str)
    def __init__(self,database,references,query,generation,parent=None,filters=None):
        super().__init__(parent);self.database=database;self.references=references;self.query=query;self.generation=generation
        self.filters=dict(filters or {})
    def run(self):
        db=connect_db(self.database,wal=False)
        try:
            db.set_progress_handler(lambda:int(self.isInterruptionRequested()),1000)
            db.create_function('casefold',1,lambda value:(value or '').casefold())
            from .organize import field
            db.create_function('metadata_field',2,field)
            from .discovery import date_value
            db.create_function('image_date',3,date_value)
            db.create_function('mtime_date',2,_mtime_date_from_meta)
            db.create_function('stamp_ge_ns',2,_stamp_ge_ns)
            db.execute('CREATE TEMP TABLE refs(path TEXT PRIMARY KEY,title TEXT)')
            db.executemany('INSERT OR IGNORE INTO refs VALUES(?,?)',self.references)
            db.commit()

            # 명시적 읽기 트랜잭션으로 백그라운드 백필 도중에도 모든 조회가 동일 스냅샷을 보도록 고정합니다.
            db.execute('BEGIN')
            has_meta=has_image_index_meta(db)
            has_vlm_search=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vlm_search'").fetchone() is not None
            has_any_meta=has_meta and db.execute('SELECT 1 FROM image_index_meta LIMIT 1').fetchone() is not None
            all_synced=False
            if has_meta:
                all_synced=db.execute(
                    'SELECT 1 FROM image_index i '
                    'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                    'WHERE m.path IS NULL LIMIT 1'
                ).fetchone() is None

            scope=self.filters.get('scope','all')
            words=self.query.casefold().split()
            source_filter=(self.filters.get('source') or '').casefold()
            models_filter=(self.filters.get('models') or '').casefold()

            # FTS5 trigram 후보 사전 필터링: 3글자 이상 토큰이 있을 때 후보 집합을 수 ms 만에 축소
            use_candidates=False
            if has_any_meta and has_image_fts(db):
                fts_parts=[]
                if words:
                    if scope=='all':
                        q=fts_match_query(words)
                        if q:fts_parts.append(q)
                    elif scope in ('positive','negative','work','tags'):
                        q=fts_match_query(words,scope)
                        if q:fts_parts.append(q)
                if source_filter:
                    q=fts_match_query([source_filter],'source')
                    if q:fts_parts.append(q)
                if models_filter:
                    q=fts_match_query([models_filter],'models')
                    if q:fts_parts.append(q)
                if fts_parts:
                    fts_query=' AND '.join(fts_parts)
                    db.execute('CREATE TEMP TABLE fts_candidates(path TEXT PRIMARY KEY)')
                    db.execute(
                        'INSERT OR IGNORE INTO fts_candidates(path) '
                        'SELECT m.path FROM image_fts f '
                        'JOIN image_index_meta m ON m.id=f.rowid '
                        'JOIN refs r ON r.path=m.path '
                        'WHERE image_fts MATCH ?',
                        (fts_query,),
                    )
                    # 미동기화/외부변경/초대형(has_full_fts=0)/커스텀타이틀 행은 폴백 후보로 포함해 재현율 100% 보장
                    db.execute(
                        'INSERT OR IGNORE INTO fts_candidates(path) '
                        'SELECT r.path FROM refs r '
                        'LEFT JOIN image_index_meta m ON m.path=r.path '
                        'WHERE m.path IS NULL'
                    )
                    if not all_synced:
                        db.execute(
                            'INSERT OR IGNORE INTO fts_candidates(path) '
                            'SELECT i.path FROM image_index i '
                            'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'WHERE m.path IS NULL'
                        )
                    db.execute(
                        'INSERT OR IGNORE INTO fts_candidates(path) '
                        'SELECT path FROM image_index_meta WHERE fts_dirty<>0'
                    )
                    if words and scope=='all':
                        db.execute(
                            'INSERT OR IGNORE INTO fts_candidates(path) '
                            'SELECT path FROM image_index_meta WHERE has_full_fts=0'
                        )
                        if has_vlm_search:
                            db.execute(
                                'INSERT OR IGNORE INTO fts_candidates(path) '
                                'SELECT path FROM vlm_search WHERE text<>\'\''
                            )
                        custom_titles=[
                            (p,) for p,t in self.references
                            if str(p).replace('\\','/').rsplit('/',1)[-1].casefold()!=(t or '').casefold()
                        ]
                        if custom_titles:
                            db.executemany('INSERT OR IGNORE INTO fts_candidates(path) VALUES(?)',custom_titles)
                    use_candidates=True

            # 모든 image_index가 동기화되어 있고 scope != 'all'이면 거대한 image_index 본문 조인 자체를 생략
            skip_index_join=all_synced and scope!='all'
            if skip_index_join:
                pos_expr="coalesce(m.positive,'')"
                neg_expr="coalesce(m.negative,'')"
                src_expr="coalesce(m.source,'')"
                mod_expr="coalesce(m.models,'')"
                pix_expr="coalesce(m.pixels,0)"
                asp_expr="coalesce(m.aspect,'unknown')"
                gen_expr="coalesce(m.generated_date,'')"
                mod_date_expr='mtime_date(m.mtime_ns,m.stamp)'
                mtime_expr='m.mtime_ns'
            elif has_any_meta:
                pos_expr="CASE WHEN m.path IS NOT NULL THEN m.positive ELSE metadata_field(i.searchable,'positive') END"
                neg_expr="CASE WHEN m.path IS NOT NULL THEN m.negative ELSE metadata_field(i.searchable,'negative') END"
                src_expr="CASE WHEN m.path IS NOT NULL THEN m.source ELSE metadata_field(i.searchable,'source') END"
                mod_expr="CASE WHEN m.path IS NOT NULL THEN m.models ELSE metadata_field(i.searchable,'models') END"
                pix_expr="CASE WHEN m.path IS NOT NULL THEN m.pixels ELSE metadata_field(i.searchable,'pixels') END"
                asp_expr="CASE WHEN m.path IS NOT NULL THEN m.aspect ELSE metadata_field(i.searchable,'aspect') END"
                gen_expr="CASE WHEN m.path IS NOT NULL THEN m.generated_date ELSE image_date(i.searchable,i.stamp,'generated') END"
                mod_date_expr="CASE WHEN m.path IS NOT NULL THEN mtime_date(m.mtime_ns,m.stamp) ELSE image_date(i.searchable,i.stamp,'modified') END"
                mtime_expr=None
            else:
                pos_expr="metadata_field(i.searchable,'positive')"
                neg_expr="metadata_field(i.searchable,'negative')"
                src_expr="metadata_field(i.searchable,'source')"
                mod_expr="metadata_field(i.searchable,'models')"
                pix_expr="metadata_field(i.searchable,'pixels')"
                asp_expr="metadata_field(i.searchable,'aspect')"
                gen_expr="image_date(i.searchable,i.stamp,'generated')"
                mod_date_expr="image_date(i.searchable,i.stamp,'modified')"
                mtime_expr=None

            vlm_expr="coalesce(v.text,'')" if has_vlm_search else "''"
            # SQL streams disk pages. Python receives only matching references, never all blobs/text.
            all_text=f"casefold(r.title||char(10)||coalesce(i.searchable,'')||char(10)||coalesce(a.draft,'')||char(10)||coalesce(a.negative,'')||char(10)||coalesce(a.memo,'')||char(10)||coalesce(t.text,'')||char(10)||({vlm_expr}))"
            text={
                'filename':'casefold(r.title)',
                'positive':pos_expr,
                'negative':neg_expr,
                'work':"casefold(coalesce(a.draft,'')||char(10)||coalesce(a.negative,'')||char(10)||coalesce(a.memo,''))",
                'tags':'casefold(t.text)',
                'vlm':f'casefold({vlm_expr})',
            }.get(scope,all_text)
            clauses=[f'instr({text},?)>0' for word in words];params=list(words)
            if source_filter:
                clauses.append(f'instr({src_expr},?)>0');params.append(source_filter)
            if models_filter:
                clauses.append(f'instr({mod_expr},?)>0');params.append(models_filter)
            if self.filters.get('pixels'):
                clauses.append(f'{pix_expr}>=?');params.append(int(self.filters['pixels']))
            if self.filters.get('days'):
                import time
                cutoff_ns=int((time.time()-int(self.filters['days'])*86400)*1e9)
                if mtime_expr is not None:
                    clauses.append(f'({mtime_expr}>=? OR ({mtime_expr} IS NULL AND stamp_ge_ns(m.stamp,?)=1))');params.extend([cutoff_ns,cutoff_ns])
                elif has_any_meta:
                    clauses.append("(CASE WHEN m.path IS NOT NULL THEN (CASE WHEN m.mtime_ns IS NOT NULL THEN m.mtime_ns>=? ELSE stamp_ge_ns(m.stamp,?)=1 END) ELSE CAST(substr(i.stamp,1,instr(i.stamp,':')-1) AS INTEGER)>=? END)")
                    params.extend([cutoff_ns,cutoff_ns,cutoff_ns])
                else:
                    clauses.append("CAST(substr(i.stamp,1,instr(i.stamp,':')-1) AS INTEGER)>=?");params.append(cutoff_ns)
            if self.filters.get('aspect'):
                clauses.append(f'{asp_expr}=?');params.append(self.filters['aspect'])
            date_kind=self.filters.get('date_kind','modified')
            date_expr=gen_expr if date_kind=='generated' else mod_date_expr
            if self.filters.get('date_unknown'):
                clauses.append(f"{date_expr}=''")
            else:
                for key,operator in [('date_from','>='),('date_to','<=')]:
                    if self.filters.get(key):
                        clauses.append(f"{date_expr}<>'' AND {date_expr}{operator}?")
                        params.append(self.filters[key])
            if self.filters.get('favorite'):clauses.append('EXISTS (SELECT 1 FROM favorites f WHERE f.path=r.path)')
            if self.filters.get('rating'):
                clauses.append('EXISTS (SELECT 1 FROM favorites f WHERE f.path=r.path AND f.rating>=?)');params.append(int(self.filters['rating']))
            if self.filters.get('collection'):
                clauses.append('EXISTS (SELECT 1 FROM collection_items c WHERE c.path=r.path AND c.name=?)');params.append(self.filters['collection'])
            if self.filters.get('tagged'):clauses.append('t.path IS '+('NULL' if self.filters['tagged']=='no' else 'NOT NULL'))
            where=' AND '.join(clauses) or '1'

            base_from='fts_candidates fc JOIN refs r ON r.path=fc.path' if use_candidates else 'refs r'
            vlm_join_meta=' LEFT JOIN vlm_search v ON v.path=r.path AND v.stamp=m.stamp' if has_vlm_search else ''
            vlm_join_idx=' LEFT JOIN vlm_search v ON v.path=r.path AND v.stamp=i.stamp' if has_vlm_search else ''
            if skip_index_join:
                joins=(
                    ' LEFT JOIN image_index_meta m ON m.path=r.path'
                    ' LEFT JOIN assets a ON a.path=r.path'
                    ' LEFT JOIN tag_search t ON t.path=r.path AND t.stamp=m.stamp'
                    + vlm_join_meta
                )
            elif has_any_meta:
                joins=(
                    ' LEFT JOIN image_index i ON i.path=r.path'
                    ' LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp'
                    ' LEFT JOIN assets a ON a.path=r.path'
                    ' LEFT JOIN tag_search t ON t.path=r.path AND t.stamp=i.stamp'
                    + vlm_join_idx
                )
            else:
                joins=(
                    ' LEFT JOIN image_index i ON i.path=r.path'
                    ' LEFT JOIN assets a ON a.path=r.path'
                    ' LEFT JOIN tag_search t ON t.path=r.path AND t.stamp=i.stamp'
                    + vlm_join_idx
                )
            matches={path for (path,) in db.execute(f'SELECT r.path FROM {base_from}{joins} WHERE {where}',params)}
            if not self.isInterruptionRequested():self.result.emit((self.generation,matches))
        except sqlite3.OperationalError as exc:
            if not self.isInterruptionRequested():self.failed.emit(str(exc))
        finally:
            if db.in_transaction:db.rollback()
            db.close()

class SearchExtras(OrderedDict):
    """Compatibility cache for the active work/tag callbacks, bounded to 128 paths."""
    def __init__(self,store):super().__init__();self.store=store
    def get(self,key,default=None):return self.setdefault(key,default if default is not None else {})
    def setdefault(self,key,default=None):
        if key not in self:
            value=self.store.search_extras(key).get(key,default if default is not None else {})
            self[key]=value
            while len(self)>128:self.popitem(last=False)
        self.move_to_end(key);return self[key]
