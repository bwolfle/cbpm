"""Optionale Benachrichtigungen (kostenlos): ntfy (selbst gehostet oder ntfy.sh) oder Telegram-Bot.
Standard: aus. Drosselung gegen unnötige Meldungen."""
from __future__ import annotations

import os
import time

import requests

from .broker.auth import _read_secret

_last: dict[str, float] = {}


def send(title: str, message: str, key: str | None = None, min_interval_s: int = 3600, priority: str = "default") -> bool:
    key = key or title
    if time.time() - _last.get(key, 0) < min_interval_s:
        return False
    _last[key] = time.time()
    ok = False
    try:
        url = os.environ.get("NTFY_URL")  # z. B. https://ntfy.example.de/cbpm-<zufall>
        if url:
            h = {"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Priority": priority}
            tok = _read_secret("NTFY_TOKEN")
            if tok:
                h["Authorization"] = f"Bearer {tok}"
            requests.post(url, data=message.encode(), headers=h, timeout=10)
            ok = True
        bot, chat = _read_secret("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if bot and chat:
            requests.post(f"https://api.telegram.org/bot{bot}/sendMessage", json={"chat_id": chat, "text": f"{title}\n{message}"}, timeout=10)
            ok = True
    except requests.RequestException:
        return False
    return ok
