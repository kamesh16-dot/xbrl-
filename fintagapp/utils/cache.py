# fintagapp/utils/simple_cache.py

import time
from threading import Lock

class SimpleCache:
    def __init__(self):
        self._cache = {}
        self._lock = Lock()
    
    def get(self, key):
        with self._lock:
            if key in self._cache:
                value, expiry = self._cache[key]
                if expiry is None or expiry > time.time():
                    return value
                else:
                    del self._cache[key]
        return None
    
    def set(self, key, value, timeout=None):
        with self._lock:
            expiry = None if timeout is None else time.time() + timeout
            self._cache[key] = (value, expiry)
    
    def delete(self, key):
        with self._lock:
            if key in self._cache:
                del self._cache[key]
    
    def clear(self):
        with self._lock:
            self._cache.clear()

simple_cache = SimpleCache()