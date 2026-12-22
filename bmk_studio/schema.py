"""SQLite 스키마 정본과 스키마 버전 상수.

`core.py`, `organize.py`, `discovery.py` 간 순환 import를 없애고
`library.sqlite3`의 `PRAGMA user_version` 마이그레이션 기반을 제공합니다.
"""

SCHEMA_VERSION = 4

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
CREATE TABLE IF NOT EXISTS vlm_cache(cache_key TEXT PRIMARY KEY, result TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vlm_runs(path TEXT NOT NULL, scope_key TEXT NOT NULL, stamp TEXT NOT NULL,
    cache_key TEXT NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(path, scope_key));
CREATE TABLE IF NOT EXISTS vlm_search(path TEXT PRIMARY KEY, stamp TEXT NOT NULL, text TEXT NOT NULL);
'''

INDEX_SCHEMA = '''
CREATE INDEX IF NOT EXISTS idx_history_note_id ON history(note_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title);
CREATE INDEX IF NOT EXISTS idx_note_meta_archived_category ON note_meta(archived, category, note_id);
CREATE INDEX IF NOT EXISTS idx_large_thumbnails_used ON large_thumbnails(used);
CREATE INDEX IF NOT EXISTS idx_collection_items_path ON collection_items(path);
CREATE INDEX IF NOT EXISTS idx_note_sync_path ON note_sync(path);
CREATE INDEX IF NOT EXISTS idx_image_index_path_stamp ON image_index(path, stamp);
CREATE INDEX IF NOT EXISTS idx_vlm_runs_path ON vlm_runs(path);
'''

SEARCH_SCHEMA = '''
CREATE TABLE IF NOT EXISTS image_index_meta(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    stamp TEXT,
    filename TEXT NOT NULL DEFAULT '',
    positive TEXT NOT NULL DEFAULT '',
    negative TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    models TEXT NOT NULL DEFAULT '',
    pixels INTEGER NOT NULL DEFAULT 0,
    aspect TEXT NOT NULL DEFAULT 'unknown',
    generated_date TEXT NOT NULL DEFAULT '',
    mtime_ns INTEGER,
    has_full_fts INTEGER NOT NULL DEFAULT 1,
    fts_dirty INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_image_index_meta_generated ON image_index_meta(generated_date);
CREATE INDEX IF NOT EXISTS idx_image_index_meta_pixels ON image_index_meta(pixels);
CREATE INDEX IF NOT EXISTS idx_image_index_meta_aspect ON image_index_meta(aspect);
CREATE INDEX IF NOT EXISTS idx_image_index_meta_mtime ON image_index_meta(mtime_ns);
CREATE INDEX IF NOT EXISTS idx_image_index_meta_dirty ON image_index_meta(fts_dirty) WHERE fts_dirty <> 0;
CREATE INDEX IF NOT EXISTS idx_image_index_meta_partial ON image_index_meta(has_full_fts) WHERE has_full_fts = 0;
CREATE TRIGGER IF NOT EXISTS trg_assets_ai AFTER INSERT ON assets BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_assets_au AFTER UPDATE OF draft, negative, memo ON assets BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_assets_ad AFTER DELETE ON assets BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = OLD.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_tag_search_ai AFTER INSERT ON tag_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_tag_search_au AFTER UPDATE OF stamp, text ON tag_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_tag_search_ad AFTER DELETE ON tag_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = OLD.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_vlm_search_ai AFTER INSERT ON vlm_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_vlm_search_au AFTER UPDATE OF stamp, text ON vlm_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_vlm_search_ad AFTER DELETE ON vlm_search BEGIN
    UPDATE image_index_meta SET fts_dirty = 1 WHERE path = OLD.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_image_index_ai AFTER INSERT ON image_index BEGIN
    DELETE FROM image_index_meta WHERE path = NEW.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_image_index_au AFTER UPDATE OF stamp, searchable ON image_index BEGIN
    DELETE FROM image_index_meta WHERE path = OLD.path;
END;
CREATE TRIGGER IF NOT EXISTS trg_image_index_ad AFTER DELETE ON image_index BEGIN
    DELETE FROM image_index_meta WHERE path = OLD.path;
END;
'''

FTS_SCHEMA = '''
CREATE VIRTUAL TABLE IF NOT EXISTS image_fts USING fts5(
    filename,
    positive,
    negative,
    source,
    models,
    work,
    tags,
    extra,
    tokenize='trigram case_sensitive 1'
);
CREATE TRIGGER IF NOT EXISTS trg_image_index_meta_ad AFTER DELETE ON image_index_meta BEGIN
    DELETE FROM image_fts WHERE rowid = OLD.id;
END;
'''

ALL_SCHEMA = ORGANIZE_SCHEMA + DISCOVERY_SCHEMA + CORE_SCHEMA + INDEX_SCHEMA + SEARCH_SCHEMA
