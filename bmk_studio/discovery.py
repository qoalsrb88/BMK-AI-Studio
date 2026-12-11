"""Read-only discovery helpers: dates, completion and visual candidate groups."""
import json,re,hashlib,math,sqlite3
from datetime import datetime
from collections import Counter
from contextlib import closing
from .organize import metadata_record,field
from .core import connect_db,file_stamp,load_image,has_image_index_meta,has_image_fts,fts_match_query
from .schema import DISCOVERY_SCHEMA as SCHEMA

_WORD_RE=re.compile(r'[\w-]{2,80}')
_COMPLETION_ALL_FTS_COLS=('filename','positive','negative','work','tags')

def generated_date(searchable):
    """Only explicit creation fields; no filename, seed or file-time guessing."""
    record=metadata_record(searchable);raw=record.get('raw',{})
    if not isinstance(raw,dict):return ''
    raw={str(key).casefold():value for key,value in raw.items()};exif=raw.get('exif',{});xmp=record.get('xmp',{})
    candidates=[raw.get('creation time'),raw.get('datetimeoriginal')]
    if isinstance(exif,dict):candidates.append({str(k).casefold():v for k,v in exif.items()}.get('datetimeoriginal'))
    if isinstance(xmp,dict):
        xmp={str(k).casefold():v for k,v in xmp.items()};candidates.extend(xmp.get(k) for k in ('createdate','create_date','created','datecreated'))
    for value in candidates:
        if not isinstance(value,str):continue
        match=re.match(r'^(\d{4})[-:](\d{2})[-:](\d{2})(?:[ Tt]|$)',value.strip())
        if match:
            try:return datetime(*map(int,match.groups())).strftime('%Y-%m-%d')
            except ValueError:pass
    return ''

def date_value(searchable,stamp,kind):
    if kind=='generated':return generated_date(searchable)
    if not isinstance(stamp,str):return ''
    try:return datetime.fromtimestamp(int(stamp.split(':')[0])/1e9).strftime('%Y-%m-%d')
    except (ValueError,TypeError,OverflowError,OSError):return ''

def timeline(database,kind,cancelled=lambda:False):
    counts=Counter();missing=0
    with closing(connect_db(database,wal=False)) as db:
        db.set_progress_handler(lambda:int(cancelled()),1000)
        try:
            # 단일 읽기 트랜잭션으로 동기화·미동기화 조회가 같은 DB 스냅샷을 보도록 고정합니다.
            db.execute('BEGIN')
            if has_image_index_meta(db):
                if kind=='generated':
                    for month,cnt in db.execute(
                        'SELECT substr(m.generated_date,1,7),COUNT(*) '
                        'FROM image_index i '
                        'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                        'WHERE i.path NOT IN (SELECT path FROM library_hidden) '
                        'GROUP BY substr(m.generated_date,1,7)'
                    ):
                        if cancelled():break
                        if month:counts[month]+=cnt
                        else:missing+=cnt
                else:
                    for mtime_ns,stamp in db.execute(
                        'SELECT m.mtime_ns,m.stamp '
                        'FROM image_index i '
                        'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                        'WHERE i.path NOT IN (SELECT path FROM library_hidden)'
                    ):
                        if cancelled():break
                        if mtime_ns is None:
                            value=date_value('',stamp,kind)
                            if value:counts[value[:7]]+=1
                            else:missing+=1
                            continue
                        try:counts[datetime.fromtimestamp(mtime_ns/1e9).strftime('%Y-%m')]+=1
                        except (ValueError,TypeError,OverflowError,OSError):missing+=1
                if not cancelled():
                    for searchable,stamp in db.execute(
                        'SELECT i.searchable,i.stamp '
                        'FROM image_index i '
                        'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                        'WHERE m.path IS NULL AND i.path NOT IN (SELECT path FROM library_hidden)'
                    ):
                        if cancelled():break
                        value=date_value(searchable,stamp,kind)
                        if value:counts[value[:7]]+=1
                        else:missing+=1
            else:
                for searchable,stamp in db.execute('SELECT searchable,stamp FROM image_index WHERE path NOT IN (SELECT path FROM library_hidden)'):
                    if cancelled():break
                    value=date_value(searchable,stamp,kind)
                    if value:counts[value[:7]]+=1
                    else:missing+=1
        except sqlite3.OperationalError:
            if not cancelled():raise
        finally:
            if db.in_transaction:db.rollback()
    return sorted(counts.items(),reverse=True),missing

def _collect_completion_words(counts,text,needle):
    words={word for word in _WORD_RE.findall(text) if word.startswith(needle)}
    # Per-file frequency, bounded candidate memory even for huge libraries.
    for word in words:
        if word in counts or len(counts)<5000:counts[word]+=1

def completions(database,prefix,scope='all',cancelled=lambda:False):
    tokens=prefix.rsplit(' ',1);head=tokens[0]+' ' if len(tokens)==2 else '';needle=tokens[-1].casefold()
    if not needle:return []
    counts=Counter()
    with closing(connect_db(database,wal=False)) as db:
        db.set_progress_handler(lambda:int(cancelled()),1000)
        try:
            # 단일 읽기 트랜잭션으로 백필 도중 누락/중복 없이 같은 DB 스냅샷을 조회합니다.
            db.execute('BEGIN')
            if has_image_index_meta(db):
                use_fts=has_image_fts(db) and len(needle)>=3 and '\x00' not in needle
                if scope in ('filename','positive','negative'):
                    col=scope
                    if use_fts:
                        fts_q=fts_match_query([needle],col)
                        queries=(
                            (
                                f'SELECT m.{col} FROM image_fts f '
                                'JOIN image_index_meta m ON m.id=f.rowid '
                                'JOIN image_index i ON i.path=m.path AND i.stamp IS m.stamp '
                                'WHERE image_fts MATCH ? AND m.fts_dirty=0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (fts_q,),
                            ),
                            (
                                f'SELECT m.{col} FROM image_index i '
                                'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                                f'WHERE m.fts_dirty<>0 AND instr(m.{col},?)>0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (needle,),
                            ),
                        )
                    else:
                        queries=((
                            f'SELECT m.{col} FROM image_index i '
                            'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            f'WHERE instr(m.{col},?)>0 '
                            'AND i.path NOT IN (SELECT path FROM library_hidden)',
                            (needle,),
                        ),)
                    for sql,params in queries:
                        for (text,) in db.execute(sql,params):
                            if cancelled():return []
                            _collect_completion_words(counts,text or '',needle)
                elif scope=='work':
                    if use_fts:
                        fts_q=fts_match_query([needle],'work')
                        queries=(
                            (
                                'SELECT a.draft,a.negative FROM image_fts f '
                                'JOIN image_index_meta m ON m.id=f.rowid '
                                'JOIN image_index i ON i.path=m.path AND i.stamp IS m.stamp '
                                'JOIN assets a ON a.path=i.path '
                                'WHERE image_fts MATCH ? AND m.fts_dirty=0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (fts_q,),
                            ),
                            (
                                'SELECT a.draft,a.negative FROM image_index i '
                                'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                                'JOIN assets a ON a.path=i.path '
                                'WHERE m.fts_dirty<>0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (),
                            ),
                        )
                    else:
                        queries=((
                            'SELECT a.draft,a.negative FROM image_index i '
                            'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'JOIN assets a ON a.path=i.path '
                            'WHERE i.path NOT IN (SELECT path FROM library_hidden)',
                            (),
                        ),)
                    for sql,params in queries:
                        for draft,negative in db.execute(sql,params):
                            if cancelled():return []
                            _collect_completion_words(counts,((draft or '')+' '+(negative or '')).casefold(),needle)
                elif scope=='tags':
                    if use_fts:
                        fts_q=fts_match_query([needle],'tags')
                        queries=(
                            (
                                'SELECT t.text FROM image_fts f '
                                'JOIN image_index_meta m ON m.id=f.rowid '
                                'JOIN image_index i ON i.path=m.path AND i.stamp IS m.stamp '
                                'JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                                'WHERE image_fts MATCH ? AND m.fts_dirty=0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (fts_q,),
                            ),
                            (
                                'SELECT t.text FROM image_index i '
                                'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                                'JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                                'WHERE m.fts_dirty<>0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (),
                            ),
                        )
                    else:
                        queries=((
                            'SELECT t.text FROM image_index i '
                            'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                            'WHERE i.path NOT IN (SELECT path FROM library_hidden)',
                            (),
                        ),)
                    for sql,params in queries:
                        for (tags,) in db.execute(sql,params):
                            if cancelled():return []
                            _collect_completion_words(counts,(tags or '').casefold(),needle)
                else:
                    if use_fts:
                        fts_q=fts_match_query([needle],_COMPLETION_ALL_FTS_COLS)
                        queries=(
                            (
                                'SELECT m.filename,m.positive,m.negative,a.draft,a.negative,t.text '
                                'FROM image_fts f '
                                'JOIN image_index_meta m ON m.id=f.rowid '
                                'JOIN image_index i ON i.path=m.path AND i.stamp IS m.stamp '
                                'LEFT JOIN assets a ON a.path=i.path '
                                'LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                                'WHERE image_fts MATCH ? AND m.fts_dirty=0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (fts_q,),
                            ),
                            (
                                'SELECT m.filename,m.positive,m.negative,a.draft,a.negative,t.text '
                                'FROM image_index i '
                                'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                                'LEFT JOIN assets a ON a.path=i.path '
                                'LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                                'WHERE m.fts_dirty<>0 '
                                'AND i.path NOT IN (SELECT path FROM library_hidden)',
                                (),
                            ),
                        )
                    else:
                        queries=((
                            'SELECT m.filename,m.positive,m.negative,a.draft,a.negative,t.text '
                            'FROM image_index i '
                            'JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                            'LEFT JOIN assets a ON a.path=i.path '
                            'LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                            'WHERE i.path NOT IN (SELECT path FROM library_hidden)',
                            (),
                        ),)
                    for sql,params in queries:
                        for fname,pos,neg,draft,aneg,tags in db.execute(sql,params):
                            if cancelled():return []
                            text=' '.join((fname or '',pos or '',neg or '',((draft or '')+' '+(aneg or '')).casefold(),(tags or '').casefold()))
                            _collect_completion_words(counts,text,needle)

                # 미동기화 행(raw SQL INSERT 등)만 기존 JSON 파싱 폴백으로 처리
                fallback_rows=db.execute(
                    'SELECT i.path,i.searchable,a.draft,a.negative,t.text '
                    'FROM image_index i '
                    'LEFT JOIN image_index_meta m ON m.path=i.path AND m.stamp IS i.stamp '
                    'LEFT JOIN assets a ON a.path=i.path '
                    'LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp '
                    'WHERE m.path IS NULL AND i.path NOT IN (SELECT path FROM library_hidden)'
                )
                for path,metadata,draft,negative,tags in fallback_rows:
                    if cancelled():return []
                    source={'filename':path.replace('\\','/').rsplit('/',1)[-1],'positive':field(metadata,'positive'),'negative':field(metadata,'negative'),'work':(draft or '')+' '+(negative or ''),'tags':tags or ''}
                    text=source.get(scope,' '.join(source.values())).casefold()
                    _collect_completion_words(counts,text,needle)
            else:
                rows=db.execute("SELECT i.path,i.searchable,a.draft,a.negative,t.text FROM image_index i LEFT JOIN assets a ON a.path=i.path LEFT JOIN tag_search t ON t.path=i.path AND t.stamp=i.stamp WHERE i.path NOT IN (SELECT path FROM library_hidden)")
                for path,metadata,draft,negative,tags in rows:
                    if cancelled():return []
                    source={'filename':path.replace('\\','/').rsplit('/',1)[-1],'positive':field(metadata,'positive'),'negative':field(metadata,'negative'),'work':(draft or '')+' '+(negative or ''),'tags':tags or ''}
                    text=source.get(scope,' '.join(source.values())).casefold()
                    _collect_completion_words(counts,text,needle)
        except sqlite3.OperationalError:
            if cancelled():return []
            raise
        finally:
            if db.in_transaction:db.rollback()
    return [head+word for word,count in sorted(counts.items(),key=lambda item:(-item[1],item[0]))[:20]]

def visual_signature(image):
    import numpy as np
    from PIL import Image
    gray=np.asarray(image.convert('L').resize((32,32),Image.Resampling.LANCZOS),dtype=np.float32)
    matrix=np.cos(np.pi/32*(np.arange(32)+.5)[None,:]*np.arange(8)[:,None])
    low=(matrix@gray@matrix.T).ravel()[1:];bits=low>np.median(low)
    value=sum(int(bit)<<n for n,bit in enumerate(bits))
    color=np.asarray(image.convert('RGB').resize((1,1)),dtype=np.float32).ravel()/255
    return value,image.width/image.height,color.tolist()

class HashTree:
    def __init__(self):self.root=None
    def add(self,value,index):
        if self.root is None:self.root=[value,[index],{}];return
        node=self.root
        while True:
            distance=(node[0]^value).bit_count()
            if distance==0:node[1].append(index);return
            if distance not in node[2]:node[2][distance]=[value,[index],{}];return
            node=node[2][distance]
    def find(self,value,radius):
        stack=[self.root] if self.root else []
        while stack:
            node=stack.pop();distance=(node[0]^value).bit_count()
            if distance<=radius:yield from node[1]
            stack.extend(child for edge,child in node[2].items() if distance-radius<=edge<=distance+radius)

def similar_groups(database,paths,radius=8,cancelled=lambda:False,progress=lambda value:None):
    import numpy as np
    tree=HashTree();anchors=[];groups=[];failed=[]
    with closing(connect_db(database,wal=False)) as db:
        for n,path in enumerate(paths):
            if cancelled():break
            try:
                stamp=file_stamp(path);row=db.execute('SELECT hash,aspect,color FROM visual_signatures WHERE path=? AND stamp=?',(path,stamp)).fetchone()
                if row:value,aspect,color=int(row[0],16),row[1],json.loads(row[2])
                else:
                    value,aspect,color=visual_signature(load_image(path))
                    if stamp!=file_stamp(path):raise ValueError('읽는 중 변경됨')
                    with db:db.execute('INSERT OR REPLACE INTO visual_signatures VALUES(?,?,?,?,?)',(path,stamp,hex(value),aspect,json.dumps(color)))
                match=None
                rank=(0,0.0,0.0)
                for index in tree.find(value,radius):
                    anchor=anchors[index]
                    aspect_diff=abs(math.log(aspect/anchor[1]))
                    color_diff=float(np.linalg.norm(np.asarray(color)-anchor[2]))
                    if aspect_diff<.15 and color_diff<.25:
                        match=index
                        rank=((anchor[0]^value).bit_count(),color_diff,aspect_diff)
                        break
                if match is None:
                    match=len(anchors);anchors.append((value,aspect,np.asarray(color)));groups.append([]);tree.add(value,match)
                    rank=(-1,0.0,0.0)
                groups[match].append((rank,n,path))
            except Exception as exc:failed.append((path,str(exc)))
            progress((n+1,len(paths),'시각 유사도 색인'))
    ordered_groups=[[path for _rank,_order,path in sorted(group,key=lambda item:(item[0],item[1]))] for group in groups if len(group)>1]
    return {'groups':ordered_groups,'failed':failed,'cancelled':cancelled()}
