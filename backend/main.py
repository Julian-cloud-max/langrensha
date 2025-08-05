from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from typing import List, Dict, Optional, Union
import asyncio
from fastapi.middleware.cors import CORSMiddleware
import json
import os
import logging
from datetime import datetime

from llm_adapters.openai_adapter import OpenAIAdapter
from llm_adapters.minmax_adapter import MinimaxAdapter


# --- Constants ---
PROVIDERS_JSON_PATH = "providers.json"
ROLE_ASSIGNMENTS_JSON_PATH = "role_assignments.json"
LLM_ASSIGNMENTS_JSON_PATH = "llm_assignments.json"
LLM_LOG_PATH = "llm_interactions.log"
GAME_HISTORY_JSON_PATH = "game_history.json"

# --- Logging Configuration ---
logging.basicConfig(
    filename=LLM_LOG_PATH,
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    encoding='utf-8'
)
logger = logging.getLogger(__name__)

app = FastAPI()

# --- CORS Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Pydantic Models ---
class Message(BaseModel):
    role: str
    content: str

class LLMProvider(BaseModel):
    id: int
    provider: str
    modelName: str
    apiUrl: str
    apiKey: str
    
    status: str

class ChatCompletionRequest(BaseModel):
    provider: str
    api_url: str
    api_key: str
    
    model_name: str
    messages: List[Message]
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    penalty_score: Optional[float] = None
    system: Optional[str] = None
    user_id: Optional[str] = None

class Player(BaseModel):
    id: str
    name: str
    role: str
    is_alive: bool
    llm_provider_id: int
    memory_summary: str = ""

class GameState(BaseModel):
    players: List[Player]
    day_number: int
    current_phase: str
    game_log: List[str]
    winner: Optional[str]
    status: str
    private_info: Dict[str, str] = {}
    night_events: Dict[str, str] = {}
    speaking_order: List[str] = []
    witch_id: Optional[str] = None
    witch_has_antidote: bool = True
    witch_has_poison: bool = True
    log_cursor_for_memory: int = 0

class GameHistory(BaseModel):
    id: str
    date: str
    winner: str
    duration: int
    rounds: int
    messages: int
    eliminations: int
    players: List[Dict[str, Union[str, bool]]]
    game_log: List[str]
    start_time: str
    end_time: str

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            await connection.send_text(message)

manager = ConnectionManager()

# --- Global State ---
game_state: Optional[GameState] = None
active_llm_adapters: Dict[str, any] = {}
game_start_time: Optional[str] = None
game_history: List[GameHistory] = []

# --- Adapter Factory ---
def get_adapter(provider: str):
    if provider in ["deepseek", "doubao", "kimi", "qwen"]:
        return OpenAIAdapter()
    elif provider == "minmax":
        return MinimaxAdapter()
    else:
        raise HTTPException(status_code=400, detail=f"Provider '{provider}' is not supported.")

async def llm_request_with_retry(adapter, request, max_retries=3, delay=2):
    for attempt in range(max_retries):
        try:
            response = await llm_request_with_retry(adapter, request)
            if response and (response.get('choices') or response.get('result')):
                return response
            logger.warning(f"LLM attempt {attempt + 1} failed with invalid response: {response}")
        except Exception as e:
            logger.error(f"LLM attempt {attempt + 1} failed with exception: {e}")
            if attempt + 1 == max_retries:
                raise e
        await asyncio.sleep(delay)
    raise Exception(f"LLM request failed after {max_retries} attempts.")


# --- API Endpoints ---
@app.get("/")
def read_root():
    return {"Hello": "World"}

@app.post("/api/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    adapter = get_adapter(request.provider)
    try:
        response = await llm_request_with_retry(adapter, request)
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/providers", response_model=List[LLMProvider])
def get_providers():
    if not os.path.exists(PROVIDERS_JSON_PATH):
        return []
    with open(PROVIDERS_JSON_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

@app.post("/api/v1/providers")
def save_providers(providers: List[LLMProvider]):
    with open(PROVIDERS_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump([p.dict() for p in providers], f, ensure_ascii=False, indent=4)
    return {"message": "Providers saved successfully."}

@app.post("/api/v1/providers/test")
async def test_provider(provider: LLMProvider):
    adapter = get_adapter(provider.provider)
    try:
        # Use a simple test prompt
        test_request = ChatCompletionRequest(
            provider=provider.provider,
            api_url=provider.apiUrl,
            api_key=provider.apiKey,
            model_name=provider.modelName,
            messages=[Message(role="user", content="你好")],
            temperature=0.7
        )
        response = await llm_request_with_retry(adapter, test_request)
        
        # A successful response should have choices with message content
        if response and response.get('choices') and isinstance(response['choices'], list) and len(response['choices']) > 0:
            first_choice = response['choices'][0]
            if isinstance(first_choice, dict) and first_choice.get('message') and isinstance(first_choice['message'], dict) and first_choice['message'].get('content'):
                 return {"success": True, "message": "Test successful"}
        
        return {"success": False, "detail": f"Test failed: Invalid response from API: {response}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Test failed: {str(e)}")

@app.on_event("startup")
def on_startup():
    load_game_history()

@app.post("/api/v1/game/start")
async def start_game():
    global game_state, active_llm_adapters
    if not os.path.exists(PROVIDERS_JSON_PATH) or not os.path.exists(ROLE_ASSIGNMENTS_JSON_PATH):
        raise HTTPException(status_code=400, detail="Providers or role assignments not configured.")
    
    with open(PROVIDERS_JSON_PATH, 'r', encoding='utf-8') as f:
        providers_config = json.load(f)
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f:
        role_assignments = json.load(f)
    
    if not providers_config or not role_assignments:
        raise HTTPException(status_code=400, detail="Providers or role assignments are empty.")

    llm_assignments = {}
    if os.path.exists(LLM_ASSIGNMENTS_JSON_PATH):
        with open(LLM_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f:
            llm_assignments = json.load(f)

    providers_map = {p['id']: p for p in providers_config}
    players: List[Player] = []
    active_llm_adapters = {}

    for player_name, role in role_assignments.items():
        assigned_llm_id = llm_assignments.get(player_name)
        if assigned_llm_id is None:
            raise HTTPException(status_code=400, detail=f"玩家 {player_name} 没有分配AI模型。")
        
        llm_provider_id = int(assigned_llm_id)
        if llm_provider_id not in providers_map:
            raise HTTPException(status_code=400, detail=f"玩家 {player_name} 分配的LLM (ID: {llm_provider_id}) 未找到。")
        
        provider_info = providers_map[llm_provider_id]
        adapter_instance = get_adapter(provider_info['provider'])
        active_llm_adapters[player_name] = {
            "adapter": adapter_instance,
            "config": provider_info
        }
        players.append(Player(id=player_name, name=player_name, role=role, is_alive=True, llm_provider_id=llm_provider_id))
    
    # Initialize player memories
    for player in players:
        initial_memory = f"你是 {player.name}，你的身份是 {player.role}。"
        if player.role == 'werewolf':
            werewolf_partners = [p.name for p in players if p.role == 'werewolf' and p.id != player.id]
            if werewolf_partners:
                initial_memory += f" 你的狼人同伴是: {', '.join(werewolf_partners)}。"
            else:
                initial_memory += " 你是唯一的狼人。"
        player.memory_summary = initial_memory
    
    global game_start_time
    game_start_time = datetime.now().isoformat()
    game_state = GameState(players=players, day_number=0, current_phase="initial", game_log=["游戏开始！"], winner=None, status="running")
    witch = next((p for p in players if p.role == 'witch'), None)
    if witch:
        game_state.witch_id = witch.id
        game_state.witch_has_antidote = True
        game_state.witch_has_poison = True
    logger.info("--- NEW GAME STARTED ---")
    
    # Broadcast the initial state to all clients
    await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
    
    # Start the game loop in the background
    asyncio.create_task(run_game_loop())
    
    return {"message": "Game started successfully!", "game_state": game_state.dict()}

@app.get("/api/v1/game/state", response_model=GameState)
def get_game_state():
    if game_state is None:
        raise HTTPException(status_code=404, detail="Game not started.")
    return game_state

def load_game_history():
    global game_history
    if os.path.exists(GAME_HISTORY_JSON_PATH):
        with open(GAME_HISTORY_JSON_PATH, 'r', encoding='utf-8') as f:
            game_history = [GameHistory(**record) for record in json.load(f)]

def save_game_history():
    with open(GAME_HISTORY_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump([record.dict() for record in game_history], f, ensure_ascii=False, indent=4)

def save_current_game():
    global game_state, game_start_time, game_history
    if not game_state or not game_start_time:
        return
    
    end_time = datetime.now().isoformat()
    start_dt = datetime.fromisoformat(game_start_time)
    end_dt = datetime.fromisoformat(end_time)
    duration = int((end_dt - start_dt).total_seconds() / 60)
    
    game_record = GameHistory(
        id=f"game_{int(datetime.now().timestamp())}",
        date=datetime.now().strftime("%Y-%m-%d"),
        winner=game_state.winner or "unknown",
        duration=duration,
        rounds=game_state.day_number,
        messages=len([log for log in game_state.game_log if ":" in log]),
        eliminations=len([log for log in game_state.game_log if "被淘汰" in log]),
        players=[{"name": p.name, "role": p.role, "is_alive": p.is_alive} for p in game_state.players],
        game_log=game_state.game_log,
        start_time=game_start_time,
        end_time=end_time
    )
    
    game_history.insert(0, game_record)
    game_history = game_history[:50]  # 最多保存50条记录
    save_game_history()

def check_game_over():
    global game_state
    if not game_state: return False
    living_players = [p for p in game_state.players if p.is_alive]
    werewolves = [p for p in living_players if p.role == 'werewolf']
    villagers = [p for p in living_players if p.role != 'werewolf']
    winner = None
    if not werewolves:
        winner = "villagers"
    elif len(werewolves) >= len(villagers):
        winner = "werewolves"
    if winner:
        game_state.status = "finished"
        game_state.winner = winner
        log_message = f"游戏结束！{winner.capitalize()} 阵营胜利！"
        game_state.game_log.append(log_message)
        logger.info(log_message)
        save_current_game()
        return True
    return False

async def run_game_loop():
    global game_state
    if not game_state: return

    while game_state.status == "running":
        # Broadcast current state at the beginning of each phase
        await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
        await asyncio.sleep(1) # Small delay to allow frontend to update

        current_phase = game_state.current_phase
        
        if current_phase == "initial":
            game_state.day_number = 1
            game_state.current_phase = "night"
            log_message = f"第{game_state.day_number}天 - 黑夜降临。"
            game_state.game_log.append(log_message)
            logger.info(log_message)
            await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
            await asyncio.sleep(2) # Give frontend a moment to show the message
            await process_night_phase()

        elif current_phase == "night":
            game_state.current_phase = "day_reveal"
            attacked_player_name = game_state.night_events.get("attacked")
            if attacked_player_name:
                attacked_player = next((p for p in game_state.players if p.name == attacked_player_name), None)
                if attacked_player:
                    attacked_player.is_alive = False
                    game_state.game_log.append(f"天亮了。昨晚, {attacked_player_name} 被淘汰了。")
            else:
                game_state.game_log.append("天亮了。昨晚是个平安夜。")

            poisoned_player_name = game_state.night_events.get("poisoned")
            if poisoned_player_name:
                poisoned_player = next((p for p in game_state.players if p.name == poisoned_player_name), None)
                if poisoned_player:
                    poisoned_player.is_alive = False
                    game_state.game_log.append(f"此外, {poisoned_player_name} 也被淘汰了。")
            
            game_state.night_events = {}
            await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
            await asyncio.sleep(2)

            if not check_game_over():
                game_state.current_phase = "day_speak"
                game_state.game_log.append("现在开始轮流发言。")
                all_players = game_state.players
                living_player_ids = {p.id for p in all_players if p.is_alive}
                ordered_speakers = []
                eliminated_player_index = next((i for i, p in enumerate(all_players) if p.name == attacked_player_name), -1)
                start_index = (eliminated_player_index + 1) % len(all_players) if eliminated_player_index != -1 else 0
                for i in range(len(all_players)):
                    player = all_players[(start_index + i) % len(all_players)]
                    if player.id in living_player_ids:
                        ordered_speakers.append(player.id)
                game_state.speaking_order = ordered_speakers
                await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
                await asyncio.sleep(2)

        elif current_phase == "day_speak":
            while game_state.speaking_order:
                await run_single_speech_turn()
            
            # Update memories after all speeches and before voting
            await update_memories()

            game_state.current_phase = "vote"
            game_state.game_log.append("所有玩家发言结束，现在开始投票。")
            await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
            await asyncio.sleep(2)
            await process_voting()

        elif current_phase == "vote":
            # This phase is now handled by the day_speak phase
            pass

    # Game finished
    await manager.broadcast(json.dumps({"type": "game_over", "data": game_state.dict()}))



async def process_night_phase():
    global game_state
    if not game_state: return
    # Reset private info at the start of the night
    game_state.private_info = {}
    werewolves = [p for p in game_state.players if p.role == 'werewolf' and p.is_alive]
    living_players_names = [p.name for p in game_state.players if p.is_alive]

    # --- Werewolf Discussion and Action ---
    if werewolves:
        # This part remains the same as it correctly uses logger.info for internal werewolf communication
        # and only the final result is stored in night_events, not in the public game_log.
        nominations = {}
        for werewolf in werewolves:
            llm_info = active_llm_adapters.get(werewolf.id)
            if not llm_info: continue
            prompt = f"你的记忆摘要如下:
{werewolf.memory_summary}

当前存活的玩家有: {living_players_names}。请根据你的记忆，提名一个要淘汰的玩家，并用一句话简单陈述理由。格式为：`目标：[玩家名], 理由：[一句话理由]`
            system_prompt = "你是狼人。"
            request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
            logger.info(f"PROMPT for {werewolf.name} (Werewolf Nomination):\n{prompt}")
            try:
                adapter = llm_info['adapter']
                response = await llm_request_with_retry(adapter, request)
                logger.info(f"RESPONSE for {werewolf.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                if isinstance(response, dict) and 'choices' in response and response['choices']:
                    content = response['choices'][0]['message']['content'].strip()
                    if "目标：" in content and "理由：" in content:
                        target = content.split("目标：")[1].split(",")[0].strip()
                        reason = content.split("理由：")[1].strip()
                        if target in living_players_names:
                            nominations[werewolf.name] = {"target": target, "reason": reason}
            except Exception as e:
                logger.error(f"LLM call failed for {werewolf.name} nomination: {e}")

        if nominations:
            leader_wolf = werewolves[0]
            llm_info = active_llm_adapters.get(leader_wolf.id)
            if llm_info:
                nomination_summary = "\n".join([f"- {wolf}: 提议淘汰 {info['target']}, 因为 {info['reason']}" for wolf, info in nominations.items()])
                prompt = f"你的记忆摘要如下:\n{leader_wolf.memory_summary}\n\n你的同伴们经过讨论，提出了以下淘汰意向：\n{nomination_summary}\n请综合考虑后，做出最终决定。请只返回你要淘汰的玩家名字。"
                system_prompt = "你是狼人领袖。"
                request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
                logger.info(f"PROMPT for {leader_wolf.name} (Werewolf Final Decision):\n{prompt}")
                try:
                    adapter = llm_info['adapter']
                    response = await llm_request_with_retry(adapter, request)
                    logger.info(f"RESPONSE for {leader_wolf.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                    if isinstance(response, dict) and 'choices' in response and response['choices']:
                        target_name = response['choices'][0]['message']['content'].strip()
                        target_player = next((p for p in game_state.players if p.name == target_name), None)
                        if target_player and target_player.is_alive:
                            game_state.night_events["attacked"] = target_name
                            logger.info(f"Werewolves decided to attack {target_name}.")
                        else:
                            logger.warning(f"Werewolf leader chose an invalid target: {target_name}")
                    else:
                        logger.warning("Werewolf leader failed to make a decision.")
                except Exception as e:
                    logger.error(f"LLM call failed for {leader_wolf.name} final decision: {e}")
        else:
            logger.info("Werewolves failed to nominate a target.")

    # --- Seer Action ---
    seer = next((p for p in game_state.players if p.role == 'seer' and p.is_alive), None)
    if seer:
        llm_info = active_llm_adapters.get(seer.id)
        if llm_info:
            checkable_players = [p.name for p in game_state.players if p.is_alive and p.id != seer.id]
            prompt = f"你的记忆摘要如下:\n{seer.memory_summary}\n\n当前存活的玩家有: {living_players_names}。请根据你的记忆，从以下玩家中选择一人查验身份: {checkable_players}。请只返回你要查验的玩家名字。"
            system_prompt = "你是预言家."
            request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
            logger.info(f"PROMPT for {seer.name} (Seer):\n{prompt}")
            try:
                adapter = llm_info['adapter']
                response = await llm_request_with_retry(adapter, request)
                logger.info(f"RESPONSE for {seer.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                if isinstance(response, dict) and 'choices' in response and response['choices']:
                    target_name = response['choices'][0]['message']['content'].strip()
                    target_player = next((p for p in game_state.players if p.name == target_name), None)
                    if target_player:
                        is_werewolf = "狼人" if target_player.role == 'werewolf' else "好人"
                        # This is the fix: Store result in private_info, not public log
                        game_state.private_info[seer.id] = f"昨晚你查验了 {target_name}，他的身份是 {is_werewolf}。"
                        logger.info(f"Seer checked {target_name} and found they are {is_werewolf}.")
                    else:
                        logger.warning(f"Seer chose an invalid target: {target_name}")
                else:
                    logger.warning("预言家未能做出有效决定。")
            except Exception as e:
                logger.error(f"LLM call failed for {seer.name}: {e}")

    # --- Witch Action ---
    witch = next((p for p in game_state.players if p.id == game_state.witch_id and p.is_alive), None)
    if witch:
        await process_witch_action(witch)


async def process_witch_action(witch: Player):
    global game_state
    if not game_state: return

    llm_info = active_llm_adapters.get(witch.id)
    if not llm_info: return

    attacked_player_name = game_state.night_events.get("attacked")
    witch_private_info = []

    # --- Antidote Decision ---
    if game_state.witch_has_antidote and attacked_player_name:
        prompt = f"你的记忆摘要如下:\n{witch.memory_summary}\n\n昨晚 {attacked_player_name} 被狼人淘汰了。你有一瓶解药，要使用吗？请回答`是`或`否`。"
        system_prompt = "你是女巫."
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {witch.name} (Witch Antidote):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await llm_request_with_retry(adapter, request)
            logger.info(f"RESPONSE for {witch.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                decision = response['choices'][0]['message']['content'].strip()
                if '是' in decision:
                    game_state.night_events.pop("attacked", None) # Remove the attack
                    game_state.witch_has_antidote = False
                    witch_private_info.append(f"你昨晚用解药救了 {attacked_player_name}。")
                    logger.info(f"Witch used antidote to save {attacked_player_name}.")
                else:
                    witch_private_info.append(f"昨晚 {attacked_player_name} 被攻击，但你没有使用解药。")
        except Exception as e:
            logger.error(f"LLM call failed for {witch.name} antidote decision: {e}")

    # --- Poison Decision ---
    if game_state.witch_has_poison:
        living_players_names = [p.name for p in game_state.players if p.is_alive and p.id != witch.id]
        prompt = f"你的记忆摘要如下:\n{witch.memory_summary}\n\n你有一瓶毒药，要对其中一名玩家使用吗？如果想使用，请直接返回玩家名字。如果不使用，请回答`不使用`。可选择的玩家有: {living_players_names}"
        system_prompt = "你是女巫。"
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {witch.name} (Witch Poison):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await llm_request_with_retry(adapter, request)
            logger.info(f"RESPONSE for {witch.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                target_name = response['choices'][0]['message']['content'].strip()
                if target_name != '不使用' and target_name in living_players_names:
                    game_state.night_events["poisoned"] = target_name
                    game_state.witch_has_poison = False
                    witch_private_info.append(f"你昨晚用毒药淘汰了 {target_name}。")
                    logger.info(f"Witch used poison on {target_name}.")
        except Exception as e:
            logger.error(f"LLM call failed for {witch.name} poison decision: {e}")

    if witch_private_info:
        game_state.private_info[witch.id] = " ".join(witch_private_info)

async def update_memories():
    global game_state
    if not game_state: return

    new_log_entries = game_state.game_log[game_state.log_cursor_for_memory:]
    if not new_log_entries:
        return

    # Create a shared summary of the new events
    new_events_summary = "\n".join(new_log_entries)

    for player in game_state.players:
        if not player.is_alive:
            continue

        llm_info = active_llm_adapters.get(player.id)
        if not llm_info: continue

        # Add the LLM provider info to the prompt
        other_players_llm_info = []
        for p in game_state.players:
            if p.id != player.id:
                other_llm_info = active_llm_adapters.get(p.id)
                if other_llm_info:
                    other_players_llm_info.append(f"{p.name} (由 {other_llm_info['config']['modelName']} 扮演)")

        other_players_llm_info_str = ", ".join(other_players_llm_info)

        prompt = (
            f"你之前的记忆摘要是:\n---\n{player.memory_summary}\n---\n\n"
            f"自上次更新以来，游戏发生了以下新事件:\n---\n{new_events_summary}\n---\n\n"
            f"场上其他玩家和他们所使用的模型是: {other_players_llm_info_str}\n\n"
            f"请根据这些新事件，更新你的记忆和推断。总结关键信息、你对其他玩家身份的最新判断、以及你下一步的计划。保持简洁，只返回你最新的记忆摘要。"
        )
        
        system_prompt = f"你是 {player.name} ({player.role})。正在进行记忆更新。"

        request = ChatCompletionRequest(
            provider=llm_info['config']['provider'], 
            api_url=llm_info['config']['apiUrl'], 
            api_key=llm_info['config']['apiKey'], 
            model_name=llm_info['config']['modelName'], 
            messages=[Message(role="user", content=prompt)], 
            system=system_prompt
        )
        logger.info(f"PROMPT for {player.name} (Memory Update):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await llm_request_with_retry(adapter, request)
            logger.info(f"RESPONSE for {player.name} (Memory Update):\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                new_memory = response['choices'][0]['message']['content'].strip()
                player.memory_summary = new_memory
        except Exception as e:
            logger.error(f"LLM call failed for {player.name} memory update: {e}")
    
    # Update the log cursor
    game_state.log_cursor_for_memory = len(game_state.game_log)

async def run_single_speech_turn():
    global game_state
    if not game_state or not game_state.speaking_order:
        return # Should be handled by the caller

    player_id_to_speak = game_state.speaking_order.pop(0)
    player_to_speak = next((p for p in game_state.players if p.id == player_id_to_speak), None)

    if not player_to_speak or not player_to_speak.is_alive:
        return # Skip dead players

    llm_info = active_llm_adapters.get(player_to_speak.id)
    if not llm_info:
        game_state.game_log.append(f"{player_to_speak.name}: (无法连接到LLM，跳过发言)")
        return

    system_prompt = f"你是 {player_to_speak.name}，你的身份是 {player_to_speak.role}. 记住：你就是你，{player_to_speak.name}，不要说你是其他人。"
    if player_to_speak.id in game_state.private_info:
        system_prompt += f" 你的秘密信息是: {game_state.private_info[player_to_speak.id]}"
    
    living_players_str = ", ".join([p.name for p in game_state.players if p.is_alive])
    prompt_context = f"现在是第 {game_state.day_number} 天的发言阶段。场上存活的玩家有: {living_players_str}.\n"
    prompt_context += "你的记忆摘要如下:\n" + player_to_speak.memory_summary
    prompt_context += f"\n\n请根据你的记忆和以上信息，以{player_to_speak.name}的身份进行发言。记住：你是{player_to_speak.name}，不要说你是其他人。目标是帮助你的阵营获胜。请直接输出你的发言内容，开头可以说'大家好，我是{player_to_speak.name}'。"
    
    request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt_context)], system=system_prompt)
    logger.info(f"PROMPT for {player_to_speak.name} (Speech):\n{prompt_context}")
    try:
        adapter = llm_info['adapter']
        response = await llm_request_with_retry(adapter, request)
        logger.info(f"RESPONSE for {player_to_speak.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
        
        speech = None
        if isinstance(response, dict):
            if 'choices' in response and response['choices']:
                speech = response['choices'][0]['message']['content'].strip()
            elif 'result' in response:
                speech = response['result'].strip()

        if speech:
            game_state.game_log.append(f"{player_to_speak.name}: {speech}")
        else: 
            game_state.game_log.append(f"{player_to_speak.name}: (发言生成失败)")
    except Exception as e:
        game_state.game_log.append(f"{player_to_speak.name}: (发言时出现错误: {str(e)})")
        logger.error(f"LLM call failed for {player_to_speak.name}: {e}")

    # Broadcast the update after each speech and wait
    await manager.broadcast(json.dumps({"type": "state_update", "data": game_state.dict()}))
    await asyncio.sleep(2) # Pause to let players "read" the speech

async def process_voting():
    global game_state
    if not game_state: return
    votes: Dict[str, int] = {}
    living_players = [p for p in game_state.players if p.is_alive]
    living_player_names = [p.name for p in living_players]
    for voter in living_players:
        llm_info = active_llm_adapters.get(voter.id)
        if not llm_info: continue
        system_prompt = f"你是 {voter.name} ({voter.role})。"
        prompt = f"你的记忆摘要如下:\n{voter.memory_summary}\n\n根据你的记忆和刚刚结束的发言，你认为谁最可能是狼人？请从以下存活玩家中投票: {living_player_names}。请注意，作为{voter.role}，你的目标是帮助你的阵营获胜。如果你是狼人，请投票给一个好人来混淆视听；如果你是好人，请投票给一个你认为最像狼人的玩家。请只返回你投票的玩家名字。"
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {voter.name} (Vote):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await llm_request_with_retry(adapter, request)
            logger.info(f"RESPONSE for {voter.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                voted_name = response['choices'][0]['message']['content'].strip()
                if voted_name in living_player_names:
                    game_state.game_log.append(f"{voter.name} 投票给 {voted_name}。")
                    votes[voted_name] = votes.get(voted_name, 0) + 1
                else: game_state.game_log.append(f"{voter.name} 的投票 '{voted_name}' 无效。")
            else: game_state.game_log.append(f"{voter.name} 未能做出有效投票。")
        except Exception as e: game_state.game_log.append(f"{voter.name} 投票时出现错误: {str(e)}"); logger.error(f"LLM call failed for {voter.name}: {e}")
    if not votes:
        game_state.game_log.append("无人投票，本轮无人出局。")
    else:
        max_votes = max(votes.values())
        players_to_eliminate = [name for name, count in votes.items() if count == max_votes]
        if len(players_to_eliminate) == 1:
            eliminated_player_name = players_to_eliminate[0]
            eliminated_player = next((p for p in game_state.players if p.name == eliminated_player_name), None)
            if eliminated_player:
                eliminated_player.is_alive = False
                game_state.game_log.append(f"投票结果: {eliminated_player_name} 被淘汰出局。")
        else:
            game_state.game_log.append(f"投票出现平票 ({', '.join(players_to_eliminate)})，本轮无人出局。")

    await update_memories() # Reflect on voting results

    if not check_game_over():
        game_state.day_number += 1
        game_state.current_phase = "night"
        game_state.game_log.append(f"第{game_state.day_number}天 - 黑夜降临。")
        logger.info("Phase changed to night.")
        await process_night_phase()



@app.get("/api/v1/roles/assignments", response_model=Dict[str, str])
def get_role_assignments():
    if not os.path.exists(ROLE_ASSIGNMENTS_JSON_PATH): return {}
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f: return json.load(f)

@app.post("/api/v1/roles/assignments")
def save_role_assignments(assignments: Dict[str, str]):
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'w', encoding='utf-8') as f: json.dump(assignments, f, ensure_ascii=False, indent=4)
    return {"message": "Role assignments saved successfully."}

@app.get("/api/v1/llm/assignments", response_model=Dict[str, str])
def get_llm_assignments():
    if not os.path.exists(LLM_ASSIGNMENTS_JSON_PATH): return {}
    with open(LLM_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f: return json.load(f)

@app.post("/api/v1/llm/assignments")
def save_llm_assignments(assignments: Dict[str, str]):
    with open(LLM_ASSIGNMENTS_JSON_PATH, 'w', encoding='utf-8') as f: json.dump(assignments, f, ensure_ascii=False, indent=4)
    return {"message": "LLM assignments saved successfully."}

@app.get("/api/v1/game/history", response_model=List[GameHistory])
def get_game_history():
    load_game_history()
    return game_history

@app.delete("/api/v1/game/history/{game_id}")
def delete_game_history(game_id: str):
    global game_history
    game_history = [game for game in game_history if game.id != game_id]
    save_game_history()
    return {"message": f"Game {game_id} deleted successfully."}

@app.delete("/api/v1/game/history")
def clear_game_history():
    global game_history
    game_history = []
    save_game_history()
    return {"message": "All game history cleared successfully."}

@app.websocket("/ws/game")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # We are just listening for disconnects, all game logic is now server-driven
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)