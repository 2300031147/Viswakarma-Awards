"""Bounded durable detection queue; stable event IDs survive uplink interruptions."""
import json
from pathlib import Path
import sqlite3
import threading

class Outbox:
    def __init__(self,path):
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path,check_same_thread=False);self.lock=threading.RLock()
        self.db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, payload TEXT NOT NULL)');self.db.commit()
    def put(self,event):
        with self.lock:
            if self.db.execute('SELECT count(*) FROM events').fetchone()[0]>=10000:raise RuntimeError('Detection outbox is full; preserve and export its database')
            self.db.execute('INSERT OR IGNORE INTO events VALUES (?,?)',(event['drone_id']+':'+event['id'],json.dumps(event,allow_nan=False)));self.db.commit()
    def pending(self,limit=10):
        with self.lock:return [(key,json.loads(data)) for key,data in self.db.execute('SELECT id,payload FROM events ORDER BY rowid LIMIT ?',(limit,)).fetchall()]
    def remove(self,key):
        with self.lock:self.db.execute('DELETE FROM events WHERE id=?',(key,));self.db.commit()
