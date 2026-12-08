import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

SCHEMA = '''
CREATE TABLE categories(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,description TEXT,is_active INTEGER DEFAULT 1,sort_order INTEGER DEFAULT 0);
CREATE TABLE models(id INTEGER PRIMARY KEY,source TEXT NOT NULL,source_model_id TEXT NOT NULL,name TEXT NOT NULL,creator TEXT,model_type TEXT,category_id INTEGER REFERENCES categories(id),source_url TEXT,description TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,library_status TEXT DEFAULT 'pending',UNIQUE(source,source_model_id));
CREATE TABLE model_versions(id INTEGER PRIMARY KEY,model_id INTEGER NOT NULL REFERENCES models(id),source_version_id TEXT NOT NULL,version_name TEXT,base_model TEXT,description TEXT,activation_text TEXT,preferred_weight REAL,published_at TEXT,source_metadata_json TEXT,download_status TEXT DEFAULT 'pending',UNIQUE(model_id,source_version_id));
CREATE TABLE model_files(id INTEGER PRIMARY KEY,version_id INTEGER NOT NULL REFERENCES model_versions(id),source_file_id TEXT NOT NULL,filename TEXT NOT NULL,local_path TEXT,file_format TEXT,file_size INTEGER,sha256 TEXT,is_primary INTEGER DEFAULT 0,precision TEXT,download_status TEXT DEFAULT 'pending',installed_at TEXT,UNIQUE(version_id,source_file_id));
CREATE TABLE model_previews(id INTEGER PRIMARY KEY,model_id INTEGER REFERENCES models(id),version_id INTEGER NOT NULL REFERENCES model_versions(id),source_image_id TEXT,source_url TEXT,sort_order INTEGER,selected INTEGER DEFAULT 1,temporary_path TEXT,processing_status TEXT,generated_webp_path TEXT,width INTEGER,height INTEGER,frame_count INTEGER);
CREATE TABLE model_metadata(id INTEGER PRIMARY KEY,model_file_id INTEGER UNIQUE NOT NULL REFERENCES model_files(id),metadata_json TEXT,generated_metadata_json TEXT,is_approved INTEGER DEFAULT 0,approved_at TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE tags(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL);
CREATE TABLE model_tags(model_id INTEGER REFERENCES models(id),tag_id INTEGER REFERENCES tags(id),PRIMARY KEY(model_id,tag_id));
CREATE TABLE classification_rules(id INTEGER PRIMARY KEY,rule_name TEXT,match_field TEXT,match_type TEXT,match_value TEXT,category_id INTEGER REFERENCES categories(id),priority INTEGER,is_enabled INTEGER DEFAULT 1);
CREATE TABLE download_jobs(id INTEGER PRIMARY KEY,batch_id TEXT,model_id INTEGER REFERENCES models(id),version_id INTEGER REFERENCES model_versions(id),status TEXT DEFAULT 'queued',current_stage TEXT DEFAULT 'queued',progress REAL DEFAULT 0,error_message TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,completed_at TEXT);
CREATE TABLE download_history(id INTEGER PRIMARY KEY,job_id INTEGER REFERENCES download_jobs(id),event_type TEXT,message TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE settings(key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX idx_models_name ON models(name); CREATE INDEX idx_models_category ON models(category_id); CREATE INDEX idx_files_hash ON model_files(sha256); CREATE INDEX idx_files_path ON model_files(local_path); CREATE INDEX idx_jobs_status ON download_jobs(status); CREATE INDEX idx_model_tags_tag ON model_tags(tag_id); CREATE INDEX idx_versions_source ON model_versions(source_version_id);
INSERT INTO categories(name,sort_order) VALUES ('Character',1),('Style',2),('Concept',3),('Checkpoint',4),('Uncategorized',5);
'''
@contextmanager
def connect(path):
    con=sqlite3.connect(path,timeout=15); con.row_factory=sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        with con: yield con
    finally: con.close()

def migrate(path):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with connect(path) as con:
        version=con.execute('PRAGMA user_version').fetchone()[0]
        if version>3: raise RuntimeError('Database is newer than this application')
        if version==0:
            if con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
                backup=path.parent.parent/'backups'; backup.mkdir(exist_ok=True)
                with sqlite3.connect(backup/f'pre-migration-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.db') as dest: con.backup(dest)
            con.executescript('BEGIN IMMEDIATE;\n'+SCHEMA+'\nPRAGMA user_version=1;\nCOMMIT;')

        if version<2:
            if version==1:
                backup=path.parent.parent/'backups'; backup.mkdir(exist_ok=True)
                with sqlite3.connect(backup/f'pre-v2-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.db') as dest: con.backup(dest)
            con.executescript("BEGIN IMMEDIATE; CREATE TABLE review_workspace(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL DEFAULT 0, payload TEXT NOT NULL DEFAULT '[]', approved INTEGER NOT NULL DEFAULT 0); INSERT INTO review_workspace(id) VALUES (1); PRAGMA user_version=2; COMMIT;")

        if version<3:
            if version==2:
                backup=path.parent.parent/'backups'; backup.mkdir(exist_ok=True)
                with sqlite3.connect(backup/f'pre-v3-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.db') as dest: con.backup(dest)
            con.executescript("""BEGIN IMMEDIATE;
            CREATE TABLE staged_downloads(job_id INTEGER PRIMARY KEY REFERENCES download_jobs(id), revision INTEGER NOT NULL, source_model_id TEXT NOT NULL, source_version_id TEXT NOT NULL, source_file_id TEXT NOT NULL, filename TEXT NOT NULL, snapshot TEXT NOT NULL, bytes_done INTEGER DEFAULT 0, total_bytes INTEGER, speed REAL DEFAULT 0, sha256 TEXT, staged_path TEXT, UNIQUE(revision,source_model_id,source_version_id,source_file_id));
            CREATE INDEX idx_staged_hash ON staged_downloads(sha256);
            PRAGMA user_version=3; COMMIT;""")
