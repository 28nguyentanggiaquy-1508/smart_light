"""Explicitly managed local memory. No automatic transcript recording."""
import sqlite3
import re
from pathlib import Path
from contextlib import closing

KEY = re.compile(r"[a-z][a-z0-9_]{0,39}\Z")
MAX_RECORDS = 8
MAX_VALUE = 160

class MemoryStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS memory (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute('PRAGMA secure_delete=ON')
        return db

    @staticmethod
    def _key(key):
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise ValueError('Key must be 1-40 lowercase ASCII letters, digits or underscores; start with a letter.')
        return key

    def set(self, key, value):
        key = self._key(key)
        value = value.strip()
        if not value or len(value) > MAX_VALUE or any(ord(c) < 32 for c in value):
            raise ValueError('Value must be 1-160 characters, single line.')
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            exists = db.execute('SELECT 1 FROM memory WHERE key=?', (key,)).fetchone()
            if not exists and db.execute('SELECT COUNT(*) FROM memory').fetchone()[0] >= MAX_RECORDS:
                raise ValueError('Memory full: edit or delete an entry first.')
            db.execute('INSERT INTO memory(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key,value))

    def list(self):
        with closing(self._connect()) as db:
            return dict(db.execute('SELECT key,value FROM memory ORDER BY key').fetchall())

    def delete(self, key):
        with closing(self._connect()) as db, db:
            return bool(db.execute('DELETE FROM memory WHERE key=?', (self._key(key),)).rowcount)

    def clear(self):
        with closing(self._connect()) as db, db:
            db.execute('DELETE FROM memory')
