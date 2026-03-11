"""
modules/cache.py — SQLite-backed persistent cache with TTL
Thread-safe. Auto-clears expired rows on init.
"""
import json, time, threading, logging, sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

TTL_LIVE_PRICE    = 30
TTL_OHLCV_DAILY   = 300
TTL_OPTIONS_CHAIN = 60
TTL_NEWS          = 900
TTL_SECTOR        = 120
TTL_SCANNER       = 300

_DB_PATH = Path(__file__).parent / "cache.db"

class DataCache:
    def __init__(self, db_path: Path = _DB_PATH):
        self._db_path = str(db_path)
        self._lock = threading.Lock()
        self._init_db()
        self.clear_expired()

    def _connect(self):
        c = sqlite3.connect(self._db_path, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    def _init_db(self):
        with self._lock:
            with self._connect() as c:
                c.execute("""CREATE TABLE IF NOT EXISTS cache (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    expires_at REAL NOT NULL)""")
                c.commit()

    def get(self, key: str):
        try:
            with self._connect() as c:
                row = c.execute("SELECT value, expires_at FROM cache WHERE key=?", (key,)).fetchone()
            if row is None or time.time() > row["expires_at"]:
                return None
            return json.loads(row["value"])
        except Exception:
            return None

    def get_stale(self, key: str):
        try:
            with self._connect() as c:
                row = c.execute("SELECT value FROM cache WHERE key=?", (key,)).fetchone()
            return json.loads(row["value"]) if row else None
        except Exception:
            return None

    def set(self, key: str, value, ttl: int):
        try:
            with self._lock:
                with self._connect() as c:
                    c.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                              (key, json.dumps(value, default=str), time.time() + ttl))
                    c.commit()
        except Exception as e:
            logger.warning(f"Cache set error [{key}]: {e}")

    def invalidate(self, key: str):
        try:
            with self._lock:
                with self._connect() as c:
                    c.execute("DELETE FROM cache WHERE key=?", (key,))
                    c.commit()
        except Exception:
            pass

    def clear_expired(self):
        try:
            with self._lock:
                with self._connect() as c:
                    c.execute("DELETE FROM cache WHERE expires_at<?", (time.time(),))
                    c.commit()
        except Exception:
            pass

_cache = DataCache()

def get_cache() -> DataCache:
    return _cache
