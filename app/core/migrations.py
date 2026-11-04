"""Миграции схемы SQLite. Версия схемы = PRAGMA user_version = число применённых миграций.

Каждый этап разработки ДОБАВЛЯЕТ новые элементы в конец списка MIGRATIONS
(старые не редактируются).
"""

MIGRATIONS: list[str] = [
    # --- M0: ядро ---------------------------------------------------------
    """
    CREATE TABLE settings (
        key        TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    );
    CREATE TABLE profiles (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        name           TEXT NOT NULL UNIQUE,
        hardware_label TEXT,
        json           TEXT NOT NULL DEFAULT '{}',
        created        REAL
    );
    CREATE TABLE tasks (
        id           TEXT PRIMARY KEY,
        kind         TEXT NOT NULL,
        title        TEXT NOT NULL,
        params_json  TEXT NOT NULL DEFAULT '{}',
        state        TEXT NOT NULL,
        created      REAL NOT NULL,
        started      REAL,
        finished     REAL,
        duration_s   REAL,
        summary_json TEXT NOT NULL DEFAULT '{}',
        error        TEXT,
        parent_id    TEXT
    );
    CREATE INDEX idx_tasks_created ON tasks(created DESC);
    CREATE TABLE task_log (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        ts      REAL NOT NULL,
        level   TEXT NOT NULL,
        message TEXT NOT NULL
    );
    CREATE INDEX idx_task_log_task ON task_log(task_id, id);
    CREATE TABLE task_checkpoints (
        task_id    TEXT NOT NULL,
        key        TEXT NOT NULL,
        value_json TEXT NOT NULL,
        PRIMARY KEY (task_id, key)
    );
    CREATE TABLE task_steps (
        task_id TEXT NOT NULL,
        idx     INTEGER NOT NULL,
        label   TEXT,
        units   REAL NOT NULL,
        weight  REAL NOT NULL,
        seconds REAL NOT NULL,
        PRIMARY KEY (task_id, idx)
    );
    CREATE TABLE recent_paths (
        path TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        used REAL NOT NULL
    );
    """,
    # --- M2: Docling ---------------------------------------------------------
    """
    CREATE TABLE docs (
        id                    INTEGER PRIMARY KEY AUTOINCREMENT,
        md_path               TEXT NOT NULL UNIQUE,
        src_path              TEXT,
        sha256                TEXT,
        src_size              INTEGER,
        src_mtime             REAL,
        pages                 INTEGER,
        paginated             INTEGER NOT NULL DEFAULT 1,
        converted_at          REAL,
        docling_settings_json TEXT NOT NULL DEFAULT '{}',
        quality_json          TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_docs_src ON docs(src_path);
    """,
    # --- M3: полный скан -----------------------------------------------------
    """
    CREATE TABLE scan_docs (
        task_id   TEXT NOT NULL,
        doc_idx   INTEGER NOT NULL,
        md_path   TEXT NOT NULL,
        name      TEXT NOT NULL,
        chars     INTEGER NOT NULL,
        cpt       REAL NOT NULL,
        win_chars INTEGER NOT NULL,
        windows   INTEGER NOT NULL,
        PRIMARY KEY (task_id, doc_idx)
    );
    CREATE TABLE scan_windows (
        task_id       TEXT NOT NULL,
        doc_idx       INTEGER NOT NULL,
        idx           INTEGER NOT NULL,
        sub           INTEGER NOT NULL DEFAULT 0,
        start         INTEGER NOT NULL,
        end           INTEGER NOT NULL,
        status        TEXT NOT NULL,
        prompt_tokens INTEGER,
        eval_tokens   INTEGER,
        seconds       REAL,
        truncated     INTEGER NOT NULL DEFAULT 0,
        error         TEXT,
        PRIMARY KEY (task_id, doc_idx, idx, sub)
    );
    CREATE TABLE findings (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id   TEXT NOT NULL,
        doc_idx   INTEGER NOT NULL,
        idx       INTEGER NOT NULL,
        sub       INTEGER NOT NULL DEFAULT 0,
        doc       TEXT NOT NULL,
        md_path   TEXT NOT NULL,
        page_lo   INTEGER,
        page_hi   INTEGER,
        where_txt TEXT NOT NULL DEFAULT '',
        text      TEXT NOT NULL,
        quotes_json TEXT NOT NULL DEFAULT '[]',
        q_ok      INTEGER NOT NULL DEFAULT 0,
        q_near    INTEGER NOT NULL DEFAULT 0,
        q_bad     INTEGER NOT NULL DEFAULT 0,
        model     TEXT,
        created   REAL
    );
    CREATE INDEX idx_findings_task ON findings(task_id, doc_idx, idx, sub);
    CREATE TABLE scan_results (
        task_id    TEXT PRIMARY KEY,
        question   TEXT NOT NULL,
        mode       TEXT NOT NULL DEFAULT 'scan',
        llm        TEXT,
        final_text TEXT NOT NULL DEFAULT '',
        final_json TEXT NOT NULL DEFAULT '{}',
        stat_json  TEXT NOT NULL DEFAULT '{}',
        created    REAL
    );
    """,
    # --- M4: индекс для RAG, гибрида и ключевого поиска ---------------------------
    """
    CREATE TABLE index_docs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        md_path     TEXT NOT NULL UNIQUE,
        size        INTEGER NOT NULL,
        mtime_ns    INTEGER NOT NULL,
        sha256      TEXT NOT NULL,
        chars       INTEGER NOT NULL,
        chunk_chars INTEGER NOT NULL,
        overlap     INTEGER NOT NULL,
        emb_model   TEXT,
        doc_prefix  TEXT,
        dim         INTEGER,
        n_chunks    INTEGER NOT NULL DEFAULT 0,
        built_at    REAL
    );
    CREATE TABLE chunks (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id   INTEGER NOT NULL,
        idx      INTEGER NOT NULL,
        start    INTEGER NOT NULL,
        end      INTEGER NOT NULL,
        page_lo  INTEGER,
        page_hi  INTEGER,
        text     TEXT NOT NULL,
        emb      BLOB
    );
    CREATE INDEX idx_chunks_doc ON chunks(doc_id, idx);
    CREATE VIRTUAL TABLE chunks_fts USING fts5(stems, tokenize='unicode61 remove_diacritics 2');
    ALTER TABLE findings ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}';
    """,
    # --- M6: шаблоны вопросов ----------------------------------------------------
    """
    CREATE TABLE templates (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        name          TEXT NOT NULL,
        question      TEXT NOT NULL,
        prompts_json  TEXT NOT NULL DEFAULT '{}',
        settings_json TEXT NOT NULL DEFAULT '{}',
        builtin_key   TEXT UNIQUE,
        created       REAL,
        last_used     REAL,
        uses          INTEGER NOT NULL DEFAULT 0
    );
    """,
]
