"""SQLite 스키마 정본과 스키마 버전 상수.

`core.py`, `organize.py`, `discovery.py` 간 순환 import를 없애고
`library.sqlite3`의 `PRAGMA user_version` 마이그레이션 기반을 제공합니다.
"""

SCHEMA_VERSION = 3

ORGANIZE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS favorites(path TEXT PRIMARY KEY, rating INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS collections(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS collection_items(name TEXT NOT NULL,path TEXT NOT NULL,PRIMARY KEY(name,path));
'''

DISCOVERY_SCHEMA = '''
CREATE TABLE IF NOT EXISTS visual_signatures(path TEXT PRIMARY KEY,stamp TEXT,hash TEXT,aspect REAL,color TEXT);
CREATE TABLE IF NOT EXISTS semantic_vectors(path TEXT,source TEXT,signature TEXT,model TEXT,vector BLOB,PRIMARY KEY(path,source));
CREATE TABLE IF NOT EXISTS large_thumbnails(path TEXT PRIMARY KEY,stamp TEXT,thumbnail BLOB,used REAL);
'''

CORE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, updated TEXT);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, note_id TEXT, body TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS assets(path TEXT PRIMARY KEY, metadata TEXT, draft TEXT, negative TEXT, memo TEXT);
CREATE TABLE IF NOT EXISTS tags(cache_key TEXT PRIMARY KEY, scores TEXT);
CREATE TABLE IF NOT EXISTS image_index(path TEXT PRIMARY KEY, stamp TEXT, searchable TEXT, thumbnail BLOB);
CREATE TABLE IF NOT EXISTS tag_runs(path TEXT, model_signature TEXT, stamp TEXT, cache_key TEXT,
    PRIMARY KEY(path, model_signature));
CREATE TABLE IF NOT EXISTS note_meta(note_id TEXT PRIMARY KEY, category TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS history_meta(history_id INTEGER PRIMARY KEY, title TEXT, category TEXT);
CREATE TABLE IF NOT EXISTS app_state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS library_hidden(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS source_identity(path TEXT PRIMARY KEY, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tag_search(path TEXT PRIMARY KEY, stamp TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS note_sync(note_id TEXT PRIMARY KEY, path TEXT NOT NULL, file_hash TEXT NOT NULL,
    doc_hash TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL);
'''

INDEX_SCHEMA = '''
CREATE INDEX IF NOT EXISTS idx_history_note_id ON history(note_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title);
CREATE INDEX IF NOT EXISTS idx_note_meta_archived_category ON note_meta(archived, category, note_id);
CREATE INDEX IF NOT EXISTS idx_large_thumbnails_used ON large_thumbnails(used);
CREATE INDEX IF NOT EXISTS idx_collection_items_path ON collection_items(path);
CREATE INDEX IF NOT EXISTS idx_note_sync_path ON note_sync(path);
'''

ALL_SCHEMA = ORGANIZE_SCHEMA + DISCOVERY_SCHEMA + CORE_SCHEMA + INDEX_SCHEMA
