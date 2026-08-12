"""本地 JSON 持久化：模型供应商、座位配置、对局历史。"""

import json
import os

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
PROVIDERS_PATH = os.path.join(DATA_DIR, "providers.json")
SEATS_PATH = os.path.join(DATA_DIR, "seats.json")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")


def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _read(path, default):
    _ensure_dir()
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def _write(path, data):
    _ensure_dir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_providers():
    return _read(PROVIDERS_PATH, [])


def save_providers(providers):
    _write(PROVIDERS_PATH, providers)


def load_seats():
    return _read(SEATS_PATH, None)


def save_seats(seats):
    _write(SEATS_PATH, seats)


def load_history():
    return _read(HISTORY_PATH, [])


def save_history(history):
    _write(HISTORY_PATH, history)
