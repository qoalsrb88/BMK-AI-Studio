"""Copy a verified source's local associations to a new path; retain old records."""
import json,uuid,shutil
from pathlib import Path
from contextlib import closing
from .core import Store,connect_db,fingerprint,file_stamp,json_text,searchable_tags,sync_image_index_meta
from .sessions import Sessions

def relink_source(root,old,new):
    old=str(Path(old).resolve());new=str(Path(new).resolve())
    if old==new:raise ValueError('다른 원본 경로를 선택하세요.')
    candidate=Path(new)
    if not candidate.is_file():raise ValueError('선택한 원본 파일이 없습니다.')
    stamp=file_stamp(candidate);digest=fingerprint(candidate)
    stores=[Sessions(root),Sessions(Path(root)/'recovery')]
    created=[];committed=False
    try:
        with closing(connect_db(Path(root)/'library.sqlite3',wal=False)) as db:
            for name,repo in zip(('manual','recovery'),stores):db.execute(f'ATTACH DATABASE ? AS {name}',(str(repo.db_path),))
            db.execute('BEGIN IMMEDIATE')
            expected=set()
            identity=db.execute('SELECT hash FROM source_identity WHERE path=?',(old,)).fetchone()
            if identity:expected.add(identity[0])
            records=[]
            for name,repo in zip(('manual','recovery'),stores):
                row=db.execute(f'SELECT state,snapshot,hash,updated FROM {name}.checkpoints WHERE source=?',(old,)).fetchone()
                if row:expected.add(json.loads(row[0])['source_hash']);records.append((name,repo,row))
                if db.execute(f'SELECT 1 FROM {name}.checkpoints WHERE source=?',(new,)).fetchone():raise ValueError('새 경로에 이미 보관 작업이 있습니다. 덮어쓰지 않습니다.')
            if not expected and Path(old).is_file():expected.add(fingerprint(old))
            if not expected:raise ValueError('이 원본의 저장된 해시가 없어 동일한 파일인지 확인할 수 없습니다. 기존 원본 또는 보관 기록이 필요합니다.')
            if expected!={digest}:raise ValueError('원본 SHA256이 다릅니다. 같은 이름이나 비슷한 이미지로 재연결할 수 없습니다.')
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ('assets','image_index','tag_runs','tag_search','source_identity','vlm_runs','vlm_search'):
                if table in tables and db.execute(f'SELECT 1 FROM {table} WHERE path=?',(new,)).fetchone():raise ValueError('새 경로에 기존 작업 데이터가 있습니다. 덮어쓰지 않습니다.')
            for name,repo,row in records:
                state=json.loads(row[0]);state['source']=new;repo.validate(state)
                snapshot=(repo.folder/row[1]).resolve();snapshot.relative_to(repo.folder)
                if fingerprint(snapshot)!=row[2]:raise ValueError('보관 이미지가 손상되어 재연결을 중단했습니다.')
                target=repo.folder/(uuid.uuid4().hex+'.png')
                with snapshot.open('rb') as source,target.open('xb') as output:
                    created.append(target);shutil.copyfileobj(source,output)
                if fingerprint(target)!=row[2]:raise ValueError('보관 이미지 복사 검증에 실패했습니다.')
                db.execute(f'INSERT INTO {name}.checkpoints VALUES(?,?,?,?,?)',(new,json_text(state),target.name,row[2],row[3]))
            db.execute('INSERT INTO assets SELECT ?,metadata,draft,negative,memo FROM assets WHERE path=?',(new,old))
            db.execute('INSERT INTO image_index SELECT ?,?,searchable,thumbnail FROM image_index WHERE path=?',(new,stamp,old))
            # 재연결 검증된 원본 해시(digest)와 일치하는 캐시 키의 tag_runs만 복사해 다른 이미지 태그 오염을 방지합니다.
            db.execute(
                "INSERT INTO tag_runs SELECT ?,model_signature,?,cache_key FROM tag_runs "
                "WHERE path=? AND instr(cache_key,'|')>0 AND substr(cache_key,1,instr(cache_key,'|')-1)=?",
                (new,stamp,old,digest),
            )
            valid_texts=[]
            for (scores_json,) in db.execute(
                'SELECT t.scores FROM tag_runs r JOIN tags t ON t.cache_key=r.cache_key '
                'WHERE r.path=? ORDER BY r.rowid DESC',
                (new,),
            ):
                try:valid_texts.append(searchable_tags(json.loads(scores_json)))
                except (ValueError,TypeError,AttributeError):continue
            if valid_texts:
                old_ts=db.execute('SELECT text FROM tag_search WHERE path=?',(old,)).fetchone()
                chosen=old_ts[0] if (old_ts is not None and old_ts[0] in valid_texts) else valid_texts[0]
                db.execute('INSERT OR REPLACE INTO tag_search VALUES(?,?,?)',(new,stamp,chosen))
            if 'vlm_runs' in tables and 'vlm_cache' in tables:
                # 원본 해시(digest)와 일치하는 source 범위 VLM 실행 결과만 새 경로·스탬프로 복사합니다.
                prefix=f'vlm-v1|source|{digest}|'
                db.execute(
                    'INSERT OR REPLACE INTO vlm_runs(path,scope_key,stamp,cache_key,updated) '
                    'SELECT ?,scope_key,?,cache_key,updated FROM vlm_runs '
                    "WHERE path=? AND scope_key='source' AND substr(cache_key,1,?)=?",
                    (new,stamp,old,len(prefix),prefix),
                )
                if 'vlm_search' in tables:
                    vlm_row=db.execute(
                        'SELECT c.result FROM vlm_runs r JOIN vlm_cache c ON c.cache_key=r.cache_key '
                        "WHERE r.path=? AND r.scope_key='source' ORDER BY r.updated DESC LIMIT 1",
                        (new,),
                    ).fetchone()
                    if vlm_row is not None:
                        try:
                            vlm_data=json.loads(vlm_row[0])
                            items=vlm_data.get('items') if isinstance(vlm_data,dict) else []
                            vlm_text='\n'.join(
                                str(it.get('text','')).strip()
                                for it in (items or ())
                                if isinstance(it,dict) and str(it.get('text','')).strip()
                            ).casefold()
                            db.execute('INSERT OR REPLACE INTO vlm_search VALUES(?,?,?)',(new,stamp,vlm_text))
                        except (ValueError,TypeError,AttributeError):
                            pass
            copied_index=db.execute('SELECT searchable FROM image_index WHERE path=?',(new,)).fetchone()
            if copied_index is not None:
                sync_image_index_meta(db,new,stamp,copied_index[0])
            db.execute('INSERT INTO source_identity VALUES(?,?)',(new,digest))
            for table in ('favorites','collection_items'):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    if table=='favorites':db.execute('INSERT OR IGNORE INTO favorites SELECT ?,rating FROM favorites WHERE path=?',(new,old))
                    else:db.execute('INSERT OR IGNORE INTO collection_items SELECT name,? FROM collection_items WHERE path=?',(new,old))
            db.execute('INSERT OR IGNORE INTO library_hidden VALUES(?)',(old,))
            db.execute('DELETE FROM library_hidden WHERE path=?',(new,))
            saved=db.execute("SELECT value FROM app_state WHERE key='window'").fetchone()
            if saved:
                window=json.loads(saved[0])
                if window.get('path')==old:window['path']=new;db.execute("UPDATE app_state SET value=? WHERE key='window'",(json_text(window),))
            if file_stamp(new)!=stamp or fingerprint(new)!=digest:raise ValueError('재연결 중 원본이 변경되었습니다.')
            db.commit();committed=True
        return new
    finally:
        if not committed:
            for target in created:target.unlink(missing_ok=True)
