"""
bot/db/supabase_client.py
Singleton Supabase client shared across all DB modules.
"""

from threading import RLock

from supabase import create_client, Client, ClientOptions
from bot.config import SUPABASE_URL, SUPABASE_KEY

_client: Client | None = None
_client_lock = RLock()


def get_client() -> Client:
    """Return the singleton Supabase client, creating it on first call."""
    global _client
    with _client_lock:
        if _client is None:
            _client = create_client(
                SUPABASE_URL, SUPABASE_KEY,
                # Fail a stuck request in 20 s instead of tying up a worker thread for 2 minutes.
                options=ClientOptions(postgrest_client_timeout=20),
            )
    return _client
