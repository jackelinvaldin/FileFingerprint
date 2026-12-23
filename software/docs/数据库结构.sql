CREATE TABLE tasks(id TEXT PRIMARY KEY,created TEXT,status TEXT,config TEXT,stats TEXT);

CREATE TABLE files(id TEXT PRIMARY KEY,task TEXT,path TEXT,name TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT,phash TEXT);

CREATE INDEX task_files ON files(task,grp);

CREATE TABLE errors(id INTEGER PRIMARY KEY,task TEXT,path TEXT,message TEXT);

CREATE TABLE plans(id TEXT PRIMARY KEY,task TEXT,created TEXT,expires REAL,status TEXT,items TEXT);

CREATE TABLE operations(id TEXT PRIMARY KEY,batch TEXT,task TEXT,file_id TEXT,kind TEXT,source TEXT,target TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT,error TEXT);

CREATE INDEX op_time ON operations(created);

CREATE INDEX file_operations ON operations(file_id,kind,state);

CREATE TABLE quarantine(id TEXT PRIMARY KEY,task TEXT,original TEXT,path TEXT,sha TEXT,size INTEGER,state TEXT,created TEXT,updated TEXT,restored_path TEXT);

CREATE TABLE bin_tasks(id TEXT PRIMARY KEY,config TEXT);

CREATE TABLE bin_files(id TEXT PRIMARY KEY,task TEXT,path TEXT,size INTEGER,mtime TEXT,dev TEXT,ino TEXT,sha TEXT,grp TEXT);

CREATE INDEX bin_group ON bin_files(task,grp);

CREATE TABLE image_reviews(
    task TEXT, a TEXT, b TEXT, decision TEXT CHECK(decision IN ('similar','different')),
    updated TEXT, PRIMARY KEY(task,a,b)
);

CREATE TABLE preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL);


CREATE TABLE IF NOT EXISTS ai_runs(
    task TEXT PRIMARY KEY, model TEXT NOT NULL, summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_candidates(
    task TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    content_key TEXT NOT NULL, features TEXT NOT NULL, manual INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(task,a,b));
CREATE TABLE IF NOT EXISTS ai_cache(
    model TEXT NOT NULL, sha TEXT NOT NULL, vector BLOB NOT NULL, phash TEXT, crop TEXT, PRIMARY KEY(model,sha));
CREATE TABLE IF NOT EXISTS ai_lessons(
    task TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL,
    model TEXT NOT NULL, content_key TEXT NOT NULL, features TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('similar','different')), PRIMARY KEY(task,a,b));
CREATE INDEX IF NOT EXISTS lesson_content ON ai_lessons(model,content_key);
