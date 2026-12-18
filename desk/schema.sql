CREATE TABLE IF NOT EXISTS firms (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, last_run REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS review_firms (
 firm TEXT PRIMARY KEY REFERENCES firms, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, firm TEXT NOT NULL REFERENCES firms, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
 password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','accountant','client')),
 epoch INTEGER NOT NULL DEFAULT 0, UNIQUE(id,firm)
);
CREATE TABLE IF NOT EXISTS sessions (
 token TEXT PRIMARY KEY, user TEXT NOT NULL REFERENCES users, csrf TEXT NOT NULL, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
 id TEXT PRIMARY KEY, firm TEXT NOT NULL REFERENCES firms, name TEXT COLLATE NOCASE NOT NULL,
 version INTEGER NOT NULL DEFAULT 0, UNIQUE(firm,name), UNIQUE(id,firm)
);
CREATE TABLE IF NOT EXISTS grants (
 user TEXT, client TEXT, firm TEXT NOT NULL, PRIMARY KEY(user,client),
 FOREIGN KEY(user,firm) REFERENCES users(id,firm), FOREIGN KEY(client,firm) REFERENCES clients(id,firm)
);
-- One stable job per immutable document. Lease tokens identify individual attempts.
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, firm TEXT NOT NULL, client TEXT NOT NULL, name TEXT NOT NULL,
 sha TEXT NOT NULL, format TEXT NOT NULL, created REAL NOT NULL, state TEXT NOT NULL DEFAULT 'Queued',
 stage TEXT NOT NULL DEFAULT 'extraction', attempts INTEGER NOT NULL DEFAULT 0,
 lease TEXT, due REAL NOT NULL DEFAULT 0, error TEXT, pages INTEGER, warnings INTEGER,
 result TEXT, facts TEXT, published TEXT,
 UNIQUE(firm,client,sha), FOREIGN KEY(client,firm) REFERENCES clients(id,firm)
);
CREATE INDEX IF NOT EXISTS schedule ON jobs(state,due,firm);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY, firm TEXT NOT NULL, client TEXT NOT NULL, user TEXT NOT NULL, thread TEXT NOT NULL,
 scope TEXT NOT NULL, query TEXT NOT NULL, answer TEXT NOT NULL, created REAL NOT NULL,
 FOREIGN KEY(user,firm) REFERENCES users(id,firm), FOREIGN KEY(client,firm) REFERENCES clients(id,firm)
);
CREATE INDEX IF NOT EXISTS conversation ON messages(user,client,thread,scope,id);
CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
 tenant, workspace, document, body, heading, context UNINDEXED, source UNINDEXED,
 tokenize='unicode61 remove_diacritics 2'
);
