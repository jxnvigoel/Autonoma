"""
The AI service keys a user brings (first start, and Settings > API keys).

A key is tested with the service before it is saved, so a typo or an expired key is found here and not halfway
through a build. Keys go only to their own service, are stored in the local .env, and are never returned.
"""
import os
import threading
import time
from typing import Any, Dict, List, Tuple

import requests

# "check_url" must need a valid key: OpenRouter's model list is public, so its key page is asked instead.
PROVIDERS: List[Dict[str, Any]] = [
    {"id": "groq", "label": "Groq", "env": "GROQ_API_KEY", "required": True, "starts_with": "gsk_",
     "signup": "https://console.groq.com/keys", "check_url": "https://api.groq.com/openai/v1/models",
     "about": "Runs the agents. Has a free plan with daily limits."},
    {"id": "openrouter", "label": "OpenRouter", "env": "OPENROUTER_API_KEY", "required": False, "starts_with": "sk-or-",
     "signup": "https://openrouter.ai/keys", "check_url": "https://openrouter.ai/api/v1/key",
     "about": "Paid models for longer builds. You pay OpenRouter for what you use."},
]

_CHECK_TTL_S = 600
_cache: Dict[str, Tuple[str, str, float]] = {}  # provider -> (key, result, time)
_lock = threading.Lock()


def provider(provider_id: str) -> Dict[str, Any]:
    return next((p for p in PROVIDERS if p["id"] == provider_id), {})


def saved_key(p: Dict[str, Any]) -> str:
    key = os.environ.get(p["env"], "").strip().strip("'\"").strip()
    return "" if key.startswith("your_") else key


def check_key(p: Dict[str, Any], key: str, fresh: bool = False) -> str:
    """'ok', 'rejected' (the service refused the key) or 'unknown' (no answer, so nothing can be said about it)."""
    with _lock:
        hit = _cache.get(p["id"])
    if hit and not fresh and hit[0] == key and time.time() - hit[2] < _CHECK_TTL_S:
        return hit[1]
    try:
        res = requests.get(p["check_url"], headers={"Authorization": f"Bearer {key}"}, timeout=8)
    except (requests.RequestException, ValueError, UnicodeError):
        return "unknown"
    if res.status_code == 401:  # a 403 can be a network or region block, which says nothing about the key
        result = "rejected"
    elif res.status_code == 200:
        result = "ok"
    else:
        return "unknown"
    with _lock:
        _cache[p["id"]] = (key, result, time.time())
    return result


def status() -> List[Dict[str, Any]]:
    """Every service with the state of its key: missing, ok, rejected or unknown. Never the key."""
    out = []
    for p in PROVIDERS:
        key = saved_key(p)
        out.append({"id": p["id"], "label": p["label"], "required": p["required"], "signup": p["signup"],
                    "about": p["about"], "starts_with": p["starts_with"],
                    "state": check_key(p, key) if key else "missing"})
    return out
