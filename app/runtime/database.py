import sqlite3
from contextlib import closing, contextmanager


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def _transaction(db, begin):
    db.execute(begin)
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def write_transaction(db):
    return _transaction(db, 'BEGIN IMMEDIATE')


def read_transaction(db):
    return _transaction(db, 'BEGIN')


def initialize_schema(path):
    with closing(open_database(path)) as db:
        db.executescript(_SCHEMA)
        _upgrade_schema(db)


def _ensure_column(db, table, column, definition):
    columns = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
    if column not in columns:
        db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')


def _upgrade_schema(db):
    # Tables created by an earlier build lack the alignment columns.  Adding
    # them is idempotent and preserves the stored catalogue, comparisons and
    # receipts.
    _ensure_column(db, 'comparisons', 'mode', "TEXT NOT NULL DEFAULT 'normal'")
    _ensure_column(db, 'screen_submissions', 'reading', 'INTEGER')
    _ensure_column(db, 'request_outcomes', 'reading', 'INTEGER')
    _ensure_column(db, 'completions', 'mode', "TEXT NOT NULL DEFAULT 'normal'")


_SCHEMA = '''
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'published'))
);
CREATE TABLE IF NOT EXISTS specimens (
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    specimen_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    display_value TEXT,
    source_id TEXT NOT NULL CHECK (trim(source_id) <> ''),
    source_reference TEXT NOT NULL CHECK (trim(source_reference) <> ''),
    PRIMARY KEY (revision_id, specimen_id),
    UNIQUE (revision_id, ordinal)
);
CREATE TABLE IF NOT EXISTS comparisons (
    id INTEGER PRIMARY KEY,
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    status TEXT NOT NULL CHECK (status IN ('created', 'in_progress', 'submitted', 'aborted')),
    failure TEXT,
    mode TEXT NOT NULL DEFAULT 'normal',
    CHECK ((status = 'aborted') = (failure IS NOT NULL)),
    CHECK (mode IN ('normal', 'alignment'))
);
CREATE TABLE IF NOT EXISTS screen_slots (
    comparison_id INTEGER NOT NULL REFERENCES comparisons(id),
    screen_id TEXT NOT NULL CHECK (screen_id IN ('left', 'right')),
    PRIMARY KEY (comparison_id, screen_id)
);
CREATE TABLE IF NOT EXISTS client_requests (
    request_id TEXT NOT NULL PRIMARY KEY,
    comparison_id INTEGER NOT NULL,
    revision_id INTEGER NOT NULL,
    screen_id TEXT NOT NULL,
    specimen_id TEXT NOT NULL,
    UNIQUE (comparison_id, screen_id),
    UNIQUE (comparison_id, specimen_id),
    FOREIGN KEY (comparison_id, screen_id) REFERENCES screen_slots(comparison_id, screen_id),
    FOREIGN KEY (revision_id, specimen_id) REFERENCES specimens(revision_id, specimen_id)
);
CREATE TABLE IF NOT EXISTS screen_submissions (
    comparison_id INTEGER NOT NULL,
    revision_id INTEGER NOT NULL,
    screen_id TEXT NOT NULL,
    specimen_id TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE REFERENCES client_requests(request_id),
    sequence INTEGER NOT NULL CHECK (sequence IN (1, 2)),
    completed_at TEXT NOT NULL,
    reading INTEGER,
    PRIMARY KEY (comparison_id, screen_id),
    UNIQUE (comparison_id, sequence),
    FOREIGN KEY (comparison_id, screen_id) REFERENCES screen_slots(comparison_id, screen_id),
    FOREIGN KEY (revision_id, specimen_id) REFERENCES specimens(revision_id, specimen_id)
);
CREATE TABLE IF NOT EXISTS completions (
    id INTEGER PRIMARY KEY,
    comparison_id INTEGER NOT NULL UNIQUE REFERENCES comparisons(id),
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    mode TEXT NOT NULL DEFAULT 'normal',
    screens_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_outcomes (
    request_id TEXT NOT NULL PRIMARY KEY REFERENCES client_requests(request_id),
    status TEXT NOT NULL CHECK (status IN ('partial', 'complete', 'failed')),
    sequence INTEGER,
    completion_id INTEGER REFERENCES completions(id),
    failure TEXT,
    reading INTEGER,
    CHECK (
        (status = 'partial' AND sequence IS 1 AND completion_id IS NULL AND failure IS NULL)
        OR (status = 'complete' AND sequence IS 2 AND completion_id IS NOT NULL AND failure IS NULL)
        OR (status = 'failed' AND sequence IS NULL AND completion_id IS NULL AND failure IS NOT NULL)
    )
);
CREATE TABLE IF NOT EXISTS receipts (
    receipt_id TEXT NOT NULL PRIMARY KEY,
    comparison_id INTEGER NOT NULL UNIQUE REFERENCES comparisons(id),
    issued_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS published_results (
    comparison_id INTEGER PRIMARY KEY REFERENCES comparisons(id),
    completion_id INTEGER NOT NULL UNIQUE REFERENCES completions(id),
    receipt_id TEXT NOT NULL UNIQUE REFERENCES receipts(receipt_id)
);
CREATE TABLE IF NOT EXISTS retrieval_events (
    id INTEGER PRIMARY KEY,
    receipt_id TEXT NOT NULL REFERENCES receipts(receipt_id),
    request_id TEXT NOT NULL REFERENCES client_requests(request_id),
    retrieved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alignment_evidence (
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    measurement_id INTEGER NOT NULL REFERENCES comparisons(id),
    activated_at TEXT NOT NULL,
    PRIMARY KEY (revision_id, measurement_id)
);
CREATE TABLE IF NOT EXISTS alignment_sheets (
    id INTEGER PRIMARY KEY,
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    from_specimen_id TEXT NOT NULL,
    to_specimen_id TEXT NOT NULL,
    delta INTEGER NOT NULL,
    policy TEXT NOT NULL CHECK (policy IN ('fixed', 'equivalent')),
    original_basis_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (revision_id)
);
COMMIT;
'''
