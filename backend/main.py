"""FastAPI 入口：REST API + WebSocket + 前端静态服务。"""

import asyncio
import json
import logging
import os
from typing import Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import store
from .engine import GameEngine
from .llm import chat_completion
from .roles import BOARDS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(title="AI 狼人杀 · AionUI 团队模式重构版")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


# ---------- 数据模型 ----------


class ProviderIn(BaseModel):
    id: Optional[int] = None
    provider: str = "custom"
    label: str = ""
    api_url: str
    api_key: str = ""
    model: str
    status: str = "untested"
    temperature: float = 0.8


class SeatIn(BaseModel):
    name: str
    provider_id: int


class SeatsConfig(BaseModel):
    board: str
    judge: SeatIn
    seats: list[SeatIn]


class SpeedIn(BaseModel):
    speed: float


# ---------- WebSocket ----------


class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, payload: dict):
        text = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.active):
            try:
                await ws.send_text(text)
            except Exception:  # noqa: BLE001
                self.disconnect(ws)

    async def emit_state(self, state: dict):
        await self.broadcast({"type": "state", "data": state})


manager = ConnectionManager()
engine: Optional[GameEngine] = None
engine_lock = asyncio.Lock()


@app.websocket("/ws/game")
async def ws_game(websocket: WebSocket):
    await manager.connect(websocket)
    if engine:
        await websocket.send_text(json.dumps({"type": "state", "data": engine.snapshot()}, ensure_ascii=False))
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# ---------- 板子 ----------


@app.get("/api/boards")
def get_boards():
    return BOARDS


# ---------- 模型供应商 ----------


@app.get("/api/providers")
def get_providers():
    return store.load_providers()


@app.post("/api/providers")
async def save_providers(providers: list[ProviderIn]):
    data = [p.model_dump() for p in providers]
    store.save_providers(data)
    return {"message": "模型供应商已保存", "providers": data}


@app.post("/api/providers/test")
async def test_provider(provider: ProviderIn):
    try:
        result = await chat_completion(
            provider.model_dump(),
            [{"role": "user", "content": "你好，请回复：连接成功"}],
            temperature=0.2,
            max_tokens=50,
            timeout=45,
        )
        if result["content"]:
            return {"success": True, "detail": f"连接成功：{result['content'][:40]}"}
        return {"success": False, "detail": "返回内容为空"}
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "detail": str(exc)}


# ---------- 座位配置 ----------


@app.get("/api/seats")
def get_seats():
    return store.load_seats() or {}


@app.post("/api/seats")
async def save_seats(cfg: SeatsConfig):
    if cfg.board not in BOARDS:
        raise HTTPException(status_code=400, detail="未知板子")
    expected = sum(BOARDS[cfg.board]["roles"].values())
    if len(cfg.seats) != expected:
        raise HTTPException(status_code=400, detail=f"板子需要 {expected} 个座位，当前 {len(cfg.seats)} 个")
    data = cfg.model_dump()
    store.save_seats(data)
    return {"message": "座位配置已保存", "config": data}


# ---------- 对局 ----------


@app.post("/api/game/start")
async def start_game():
    global engine
    async with engine_lock:
        if engine and engine.state["status"] == "running":
            raise HTTPException(status_code=400, detail="已有进行中的对局")
        providers = store.load_providers()
        cfg = store.load_seats()
        if not cfg:
            raise HTTPException(status_code=400, detail="请先配置座位与法官")
        if not providers:
            raise HTTPException(status_code=400, detail="模型尚未保存，请先在「模型配置」中添加并保存至少 2 个模型")

        provider_map = {p["id"]: p for p in providers}
        missing = []
        for seat in cfg["seats"]:
            if seat["provider_id"] not in provider_map:
                missing.append(f"座位「{seat['name']}」")
        if cfg["judge"]["provider_id"] not in provider_map:
            missing.append("法官")
        if missing:
            raise HTTPException(status_code=400, detail="存在未配置的模型：" + "、".join(missing))

        combos = set()
        for seat in cfg["seats"] + [cfg["judge"]]:
            p = provider_map[seat["provider_id"]]
            combos.add((p["provider"], p["model"]))
        if len(combos) < 2:
            raise HTTPException(status_code=400, detail="请至少配置 2 个不同模型（法官 + 玩家 / 不同座位）")

        engine = GameEngine(providers, cfg["seats"], cfg["judge"], cfg["board"])
        engine.set_emit(manager.emit_state)
        await engine.start()
        return {"message": "对局开始", "state": engine.snapshot()}


@app.get("/api/game/state")
def game_state():
    if not engine:
        raise HTTPException(status_code=404, detail="对局未开始")
    return engine.snapshot()


@app.post("/api/game/pause")
def pause_game():
    if engine:
        engine.pause()
        return {"message": "已暂停"}
    raise HTTPException(status_code=400, detail="对局未开始")


@app.post("/api/game/resume")
def resume_game():
    if engine:
        engine.resume()
        return {"message": "已继续"}
    raise HTTPException(status_code=400, detail="对局未开始")


@app.post("/api/game/speed")
def set_speed(speed_in: SpeedIn):
    if engine:
        engine.set_speed(speed_in.speed)
        return {"message": "速度已调整", "speed": engine._speed}
    raise HTTPException(status_code=400, detail="对局未开始")


@app.post("/api/game/reset")
async def reset_game():
    global engine
    async with engine_lock:
        if engine:
            await engine.reset()
        return {"message": "已重置"}


# ---------- 历史 ----------


@app.get("/api/game/history")
def get_history():
    return store.load_history()


@app.delete("/api/game/history/{game_id}")
def delete_history(game_id: str):
    history = store.load_history()
    history = [h for h in history if h["id"] != game_id]
    store.save_history(history)
    return {"message": "已删除"}


@app.delete("/api/game/history")
def clear_history():
    store.save_history([])
    return {"message": "历史已清空"}
