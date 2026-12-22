"""Local multilingual text embeddings. No image/prompt upload or remote code."""
import json,hashlib,re,threading
from collections import OrderedDict
from pathlib import Path
from contextlib import closing
import numpy as np
from .core import connect_db,has_image_index_meta
from .model_download import download_file,verify_file,DownloadCancelled
from .organize import field

REPO='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
FILES={'onnx/model_quint8_avx2.onnx','tokenizer.json','tokenizer_config.json','config.json'}
_ENCODER_CACHE=OrderedDict()
_ENCODER_CACHE_LOCK=threading.Lock()
_ENCODER_INFLIGHT={}
_ENCODER_CACHE_MAX=2
_SQL_CHUNK=400

def _model_stamp(folder):
    folder=Path(folder).resolve()
    parts=[]
    for name in ('install_manifest.json',*sorted(FILES)):
        st=(folder/name).stat()
        parts.append((name,st.st_mtime_ns,st.st_size))
    return str(folder),tuple(parts)

def clear_encoder_cache():
    """캐시된 의미 검색 ONNX 세션을 모두 해제합니다."""
    with _ENCODER_CACHE_LOCK:
        _ENCODER_CACHE.clear()

def get_encoder(folder):
    """동일 모델 폴더의 ONNX Encoder 세션을 스탬프 검증·단일 비행(single-flight)으로 재사용합니다."""
    try:
        cache_key,stamp=_model_stamp(folder)
    except OSError:
        return Encoder(folder)
    inflight_key=(cache_key,stamp)
    while True:
        with _ENCODER_CACHE_LOCK:
            entry=_ENCODER_CACHE.get(cache_key)
            if entry is not None and entry[0]==stamp:
                _ENCODER_CACHE.move_to_end(cache_key)
                return entry[1]
            wait_event=_ENCODER_INFLIGHT.get(inflight_key)
            if wait_event is None:
                wait_event=threading.Event()
                _ENCODER_INFLIGHT[inflight_key]=wait_event
                owner=True
            else:
                owner=False
        if not owner:
            wait_event.wait()
            continue
        try:
            encoder=Encoder(folder)
            try:
                _,stamp_after=_model_stamp(folder)
            except OSError:
                return encoder
            if stamp_after==stamp:
                with _ENCODER_CACHE_LOCK:
                    _ENCODER_CACHE[cache_key]=(stamp,encoder)
                    _ENCODER_CACHE.move_to_end(cache_key)
                    while len(_ENCODER_CACHE)>_ENCODER_CACHE_MAX:
                        _ENCODER_CACHE.popitem(last=False)
            return encoder
        finally:
            with _ENCODER_CACHE_LOCK:
                _ENCODER_INFLIGHT.pop(inflight_key,None)
                wait_event.set()

def manifest():
    from huggingface_hub import HfApi
    info=HfApi(token=False).model_info(REPO,files_metadata=True,timeout=20)
    if not re.fullmatch('[0-9a-f]{40}',info.sha or ''):raise ValueError('모델 리비전 확인 실패')
    files=[]
    for entry in info.siblings:
        if entry.rfilename not in FILES|{'README.md','LICENSE','LICENSE.txt'}:continue
        if not entry.size or entry.size>600*1024**2:raise ValueError('모델 크기 확인 실패')
        files.append({'name':entry.rfilename,'size':entry.size,'algorithm':'sha256' if entry.lfs else 'git-sha1','digest':entry.lfs.sha256 if entry.lfs else entry.blob_id,'url':f'https://huggingface.co/{REPO}/resolve/{info.sha}/{entry.rfilename}?download=true'})
    if not FILES.issubset({item['name'] for item in files}):raise ValueError('필수 파일 누락')
    return {'repo':REPO,'revision':info.sha,'files':files}

def install(folder,cancelled=lambda:False,progress=lambda value:None):
    from PySide6.QtCore import QLockFile
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);lock=QLockFile(str(folder/'semantic-download.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(0):raise ValueError('의미 검색 모델 다운로드가 이미 진행 중입니다.')
    try:
        info=manifest();target=folder/('multilingual-minilm-'+info['revision'][:12]);staging=folder/'.downloads'/target.name
        if target.exists():
            if all(verify_file(target/item['name'],item) for item in info['files']):return str(target)
            raise ValueError('기존 모델이 검증되지 않습니다. 기존 폴더를 덮어쓰지 않습니다.')
        staging.mkdir(parents=True,exist_ok=True);total=sum(item['size'] for item in info['files']);done=0
        for item in info['files']:
            path=staging/item['name'];path.parent.mkdir(parents=True,exist_ok=True);base=done
            download_file(item,path,cancelled,lambda count:progress((base+count,total,'모델 다운로드')));done+=item['size']
        if cancelled():raise DownloadCancelled('다운로드 취소 · 다음 실행에서 이어받습니다.')
        (staging/'install_manifest.json').write_text(json.dumps(info,indent=2),encoding='utf-8');staging.rename(target);return str(target)
    finally:lock.unlock()

class Encoder:
    def __init__(self,folder):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        folder=Path(folder);info=json.loads((folder/'install_manifest.json').read_text(encoding='utf-8'))
        if info.get('repo')!=REPO or not re.fullmatch('[0-9a-f]{40}',info.get('revision','')):raise ValueError('지원 모델 설치 정보를 확인하세요.')
        self.key=info['revision']+':quint8-mean128-v1'
        required={entry['name']:entry for entry in info['files'] if entry['name'] in FILES}
        if set(required)!=FILES or not all(verify_file(folder/name,entry) for name,entry in required.items()):raise ValueError('의미 검색 모델 해시 검증 실패')
        self.tokenizer=Tokenizer.from_file(str(folder/'tokenizer.json'));self.tokenizer.enable_truncation(max_length=128);self.tokenizer.enable_padding(pad_id=0,pad_token='[PAD]')
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(folder/'onnx/model_quint8_avx2.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        self._lock=threading.Lock()
    def encode(self,texts):
        with self._lock:
            tokens=self.tokenizer.encode_batch(texts);values={'input_ids':np.asarray([t.ids for t in tokens],dtype=np.int64),'attention_mask':np.asarray([t.attention_mask for t in tokens],dtype=np.int64),'token_type_ids':np.asarray([t.type_ids for t in tokens],dtype=np.int64)}
            embeddings=self.session.run(None,{item.name:values[item.name] for item in self.session.get_inputs()})[0]
        mask=values['attention_mask'][...,None].astype(np.float32);vectors=(embeddings*mask).sum(axis=1)/np.maximum(mask.sum(axis=1),1)
        return (vectors/np.maximum(np.linalg.norm(vectors,axis=1,keepdims=True),1e-9)).astype(np.float32)

def _bulk_source_texts(db,chunk,source,use_meta):
    placeholders=','.join('?' for _ in chunk)
    texts={}
    if source=='positive':
        if use_meta:
            for path,pos,searchable,has_m in db.execute(
                f'SELECT i.path,m.positive,CASE WHEN m.path IS NULL THEN i.searchable END,m.path IS NOT NULL '
                f'FROM image_index i '
                f'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                f'WHERE i.path IN ({placeholders})',
                chunk,
            ):
                texts[path]=(pos if has_m else field(searchable,'positive')) or ''
        else:
            for path,searchable in db.execute(
                f'SELECT path,searchable FROM image_index WHERE path IN ({placeholders})',
                chunk,
            ):
                texts[path]=field(searchable,'positive') or ''
    elif source=='work':
        for path,draft in db.execute(
            f'SELECT i.path,a.draft FROM image_index i LEFT JOIN assets a ON a.path=i.path WHERE i.path IN ({placeholders})',
            chunk,
        ):
            texts[path]=draft or ''
    elif source=='tags':
        for path,tags in db.execute(
            f'SELECT i.path,t.text FROM image_index i LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp WHERE i.path IN ({placeholders})',
            chunk,
        ):
            texts[path]=tags or ''
    else:
        has_vlm=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vlm_search'").fetchone() is not None
        if has_vlm:
            for path,vlm_txt in db.execute(
                f'SELECT i.path,v.text FROM image_index i LEFT JOIN vlm_search v ON v.path=i.path AND v.stamp=i.stamp WHERE i.path IN ({placeholders})',
                chunk,
            ):
                texts[path]=vlm_txt or ''
        else:
            for path in chunk:
                texts[path]=''
    return texts

def search(database,paths,query,folder,source='positive',limit=100,cancelled=lambda:False,progress=lambda value:None,encoder_factory=Encoder):
    if source not in ('positive','work','tags','vlm'):raise ValueError('검색할 텍스트 출처를 선택하세요.')
    if cancelled():return {'matches':[],'skipped':0,'cancelled':True,'source':source}
    encoder=get_encoder(folder) if encoder_factory is Encoder else encoder_factory(folder)
    query_vector=np.asarray(encoder.encode([query])[0],dtype=np.float32)
    results=[];skipped=0;batch=[];score_by_key={}
    chunk_paths=[];chunk_sigs=[];chunk_vectors=[]
    total=len(paths);done=0
    def flush_chunk_scores():
        if not chunk_vectors:return
        matrix=np.vstack(chunk_vectors).astype(np.float32,copy=False)
        scores=(matrix@query_vector).tolist()
        for path_item,sig_item,score_val in zip(chunk_paths,chunk_sigs,scores):
            results.append((score_val,path_item))
            score_by_key[(path_item,sig_item)]=score_val
        chunk_paths.clear();chunk_sigs.clear();chunk_vectors.clear()
    with closing(connect_db(database,wal=False)) as db:
        use_meta=has_image_index_meta(db)
        def consume():
            nonlocal batch
            if not batch:return
            unique_order=[];unique_texts=[]
            seen_keys=set()
            for item in batch:
                key=(item[0],item[1])
                if key not in seen_keys and key not in score_by_key:
                    seen_keys.add(key);unique_order.append(item);unique_texts.append(item[2])
            encoded_scores={}
            if unique_texts:
                vectors=np.asarray(encoder.encode(unique_texts),dtype=np.float32)
                if vectors.ndim==1:vectors=vectors.reshape(1,-1)
                batch_scores=(vectors@query_vector).tolist()
                rows_to_store=[]
                for (path,signature,_text),vector,sc in zip(unique_order,vectors,batch_scores):
                    if cancelled():break
                    vec=np.asarray(vector,dtype=np.float32)
                    rows_to_store.append((path,source,signature,encoder.key,vec.tobytes()))
                    encoded_scores[(path,signature)]=sc
                    score_by_key[(path,signature)]=sc
                if rows_to_store:
                    with db:
                        db.executemany('INSERT OR REPLACE INTO semantic_vectors VALUES(?,?,?,?,?)',rows_to_store)
            for path,signature,_text in batch:
                if cancelled():break
                sc=score_by_key.get((path,signature),encoded_scores.get((path,signature)))
                if sc is not None:
                    results.append((sc,path))
            batch=[]
        for offset in range(0,total,_SQL_CHUNK):
            if cancelled():break
            chunk=paths[offset:offset+_SQL_CHUNK]
            unique_chunk=list(dict.fromkeys(chunk))
            texts=_bulk_source_texts(db,unique_chunk,source,use_meta)
            placeholders=','.join('?' for _ in unique_chunk)
            cached_map={}
            for c_path,c_sig,c_blob in db.execute(
                f'SELECT path,signature,vector FROM semantic_vectors WHERE source=? AND model=? AND path IN ({placeholders})',
                (source,encoder.key,*unique_chunk),
            ):
                cached_map[c_path]=(c_sig,c_blob)
            for path in chunk:
                if cancelled():break
                done+=1
                raw_text=texts.get(path)
                if raw_text is None:
                    skipped+=1;progress((done,total,'텍스트 의미 색인 / 검색'));continue
                text=raw_text.strip()
                if not text:
                    skipped+=1;progress((done,total,'텍스트 의미 색인 / 검색'));continue
                signature=hashlib.sha256(text.encode()).hexdigest()
                cached_score=score_by_key.get((path,signature))
                if cached_score is not None:
                    results.append((cached_score,path))
                else:
                    cached=cached_map.get(path)
                    if cached is not None and cached[0]==signature:
                        vector=np.frombuffer(cached[1],dtype=np.float32)
                        if vector.shape==query_vector.shape and np.isfinite(vector).all():
                            chunk_paths.append(path);chunk_sigs.append(signature);chunk_vectors.append(vector)
                        else:
                            batch.append((path,signature,text))
                    else:
                        batch.append((path,signature,text))
                if len(batch)>=8:consume()
                progress((done,total,'텍스트 의미 색인 / 검색'))
            flush_chunk_scores()
        if not cancelled():consume()
        flush_chunk_scores()
    return {'matches':sorted(results,reverse=True)[:limit],'skipped':skipped,'cancelled':cancelled(),'source':source}
