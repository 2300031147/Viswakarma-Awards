import json
import sqlite3
import threading
from pathlib import Path

class Store:
    def __init__(self, path):
        if path != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS documents (collection TEXT, id TEXT, data TEXT, PRIMARY KEY(collection,id))')
        self.db.commit()

    def put(self, collection, key, value):
        with self.lock:
            self.db.execute('INSERT INTO documents VALUES (?,?,?) ON CONFLICT(collection,id) DO UPDATE SET data=excluded.data', (collection, key, json.dumps(value, allow_nan=False)))
            self.db.commit()
        return value

    def all(self, collection):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute('SELECT data FROM documents WHERE collection=? ORDER BY rowid', (collection,))]

    def clear(self, collections):
        with self.lock:
            self.db.executemany('DELETE FROM documents WHERE collection=?', [(c,) for c in collections])
            self.db.commit()
