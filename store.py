"""
In-memory session store (single-user dev server).
"""

from flask import session

_store = {}  # session_id -> {"gray": np.array, "adjusted": np.array, "last_hatch": dict}


def get_store(create=True):
    """Return the store dict for the current session. Creates entry if needed."""
    sid = session.get("sid")
    if not sid and create:
        sid = str(id(session))
        session["sid"] = sid
    if sid and sid not in _store and create:
        _store[sid] = {}
    return _store.get(sid, {})
