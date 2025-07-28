from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Optional, Union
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
    elif provider == "wenxin":
        return OpenAIAdapter()
    else:
        raise HTTPException(status_code=400, detail=f"Provider '{provider}' is not supported.")

# --- API Endpoints ---
@app.get("/")
def read_root():
    return {"Hello": "World"}

@app.post("/api/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    adapter = get_adapter(request.provider)
    try:
        response = await adapter.chat_completion(request)
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/game/start")
async def start_game():
    global game_state, active_llm_adapters
    if not os.path.exists(PROVIDERS_JSON_PATH) or not os.path.exists(ROLE_ASSIGNMENTS_JSON_PATH):
        raise HTTPException(status_code=400, detail="Providers or role assignments not configured.")
    
    with open(PROVIDERS_JSON_PATH, 'r', encoding='utf-8') as f:
        providers_config = json.load(f)
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f:
        role_assignments = json.load(f)
    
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
    
    global game_start_time
    game_start_time = datetime.now().isoformat()
    game_state = GameState(players=players, day_number=0, current_phase="initial", game_log=["游戏开始！"], winner=None, status="running")
    witch = next((p for p in players if p.role == 'witch'), None)
    if witch:
        game_state.witch_id = witch.id
        game_state.witch_has_antidote = True
        game_state.witch_has_poison = True
    load_game_history()
    logger.info("--- NEW GAME STARTED ---")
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

@app.post("/api/v1/game/next_phase")
async def next_phase():
    global game_state
    if not game_state or game_state.status != 'running':
        raise HTTPException(status_code=400, detail="Game is not running.")

    current_phase = game_state.current_phase
    
    if current_phase == "initial":
        game_state.day_number = 1
        game_state.current_phase = "night"
        game_state.game_log.append(f"第{game_state.day_number}天 - 黑夜降临。")
        logger.info("Phase changed to night.")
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
            logger.info(f"Speaking order set: {game_state.speaking_order}")

    elif current_phase == "day_speak":
        while game_state.speaking_order:
            await run_single_speech_turn()
        
        game_state.current_phase = "vote"
        game_state.game_log.append("所有玩家发言结束，现在开始投票。")
        logger.info("All players have spoken. Phase changed to vote.")
        
        await process_voting()

    elif current_phase == "vote":
        # This phase is now handled by the day_speak phase
        pass
            
    return game_state

async def process_night_phase():
    global game_state
    if not game_state: return
    game_state.private_info = {}
    werewolves = [p for p in game_state.players if p.role == 'werewolf' and p.is_alive]
    living_players_names = [p.name for p in game_state.players if p.is_alive]

    # --- Werewolf Discussion and Action ---
    if werewolves:
        nominations = {}
        # 1. Collect nominations from all werewolves
        for werewolf in werewolves:
            llm_info = active_llm_adapters.get(werewolf.id)
            if not llm_info: continue
            
            prompt = f"你的同伴是 {[p.name for p in werewolves]}。当前存活的玩家有: {living_players_names}。请提名一个攻击目标，并用一句话简单陈述理由。格式为：`目标：[玩家名], 理由：[一句话理由]`"
            system_prompt = "你是狼人。"
            request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
            logger.info(f"PROMPT for {werewolf.name} (Werewolf Nomination):\n{prompt}")
            try:
                adapter = llm_info['adapter']
                response = await adapter.chat_completion(request)
                logger.info(f"RESPONSE for {werewolf.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                if isinstance(response, dict) and 'choices' in response and response['choices']:
                    content = response['choices'][0]['message']['content'].strip()
                    # Simple parsing, can be improved with regex
                    if "目标：" in content and "理由：" in content:
                        target = content.split("目标：")[1].split(",")[0].strip()
                        reason = content.split("理由：")[1].strip()
                        if target in living_players_names:
                            nominations[werewolf.name] = {"target": target, "reason": reason}
            except Exception as e:
                logger.error(f"LLM call failed for {werewolf.name} nomination: {e}")

        # 2. Final decision by the first werewolf (acting as leader)
        if nominations:
            leader_wolf = werewolves[0]
            llm_info = active_llm_adapters.get(leader_wolf.id)
            if llm_info:
                nomination_summary = "\n".join([f"- {wolf}: 提议攻击 {info['target']}, 因为 {info['reason']}" for wolf, info in nominations.items()])
                prompt = f"你的同伴们经过讨论，提出了以下攻击意向：\n{nomination_summary}\n请综合考虑后，做出最终决定。请只返回你要攻击的玩家名字。"
                system_prompt = "你是狼人领袖。"
                request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
                logger.info(f"PROMPT for {leader_wolf.name} (Werewolf Final Decision):\n{prompt}")
                try:
                    adapter = llm_info['adapter']
                    response = await adapter.chat_completion(request)
                    logger.info(f"RESPONSE for {leader_wolf.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                    if isinstance(response, dict) and 'choices' in response and response['choices']:
                        target_name = response['choices'][0]['message']['content'].strip()
                        target_player = next((p for p in game_state.players if p.name == target_name), None)
                        if target_player and target_player.is_alive:
                            game_state.game_log.append(f"狼人经过讨论，最终决定攻击 {target_name}。")
                            game_state.night_events["attacked"] = target_name
                        else: game_state.game_log.append(f"狼人领袖选择的目标 {target_name} 无效。")
                    else: game_state.game_log.append("狼人领袖未能做出有效决定。")
                except Exception as e:
                    game_state.game_log.append(f"狼人领袖决策时出现错误: {str(e)}")
                    logger.error(f"LLM call failed for {leader_wolf.name} final decision: {e}")
        else:
            game_state.game_log.append("狼人之间未能形成有效提名，无人被攻击。")

    # --- Witch Action ---
    witch = next((p for p in game_state.players if p.id == game_state.witch_id and p.is_alive), None)
    if witch:
        await process_witch_action(witch)

    seer = next((p for p in game_state.players if p.role == 'seer' and p.is_alive), None)
    if seer:
        llm_info = active_llm_adapters.get(seer.id)
        if llm_info:
            checkable_players = [p.name for p in game_state.players if p.is_alive and p.id != seer.id]
            prompt = f"当前存活的玩家有: {living_players_names}。请从以下玩家中选择一人查验身份: {checkable_players}。请只返回你要查验的玩家名字。"
            system_prompt = "你是预言家。"
            request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
            logger.info(f"PROMPT for {seer.name} (Seer):\n{prompt}")
            try:
                adapter = llm_info['adapter']
                response = await adapter.chat_completion(request)
                logger.info(f"RESPONSE for {seer.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
                if isinstance(response, dict) and 'choices' in response and response['choices']:
                    target_name = response['choices'][0]['message']['content'].strip()
                    target_player = next((p for p in game_state.players if p.name == target_name), None)
                    if target_player:
                        is_werewolf = "狼人" if target_player.role == 'werewolf' else "好人"
                        game_state.private_info[seer.id] = f"昨晚你查验了 {target_name}，他的身份是 {is_werewolf}。"
                        game_state.game_log.append("预言家进行了查验。")
                    else: game_state.game_log.append(f"预言家选择的目标 {target_name} 无效。")
                else: game_state.game_log.append("预言家未能做出有效决定。")
            except Exception as e: game_state.game_log.append(f"预言家行动时出现错误: {str(e)}"); logger.error(f"LLM call failed for {seer.name}: {e}")

async def process_witch_action(witch: Player):
    global game_state
    if not game_state: return

    llm_info = active_llm_adapters.get(witch.id)
    if not llm_info: return

    attacked_player_name = game_state.night_events.get("attacked")
    
    # --- Antidote Decision ---
    if game_state.witch_has_antidote and attacked_player_name:
        prompt = f"昨晚 {attacked_player_name} 被狼人攻击了。你有一瓶解药，要使用吗？请回答`是`或`否`。"
        system_prompt = "你是女巫。"
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {witch.name} (Witch Antidote):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await adapter.chat_completion(request)
            logger.info(f"RESPONSE for {witch.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                decision = response['choices'][0]['message']['content'].strip()
                if '是' in decision:
                    game_state.night_events.pop("attacked", None) # Remove the attack
                    game_state.witch_has_antidote = False
                    game_state.game_log.append(f"女巫使用了灵药，救活了 {attacked_player_name}。")
        except Exception as e:
            logger.error(f"LLM call failed for {witch.name} antidote decision: {e}")

    # --- Poison Decision ---
    if game_state.witch_has_poison:
        living_players_names = [p.name for p in game_state.players if p.is_alive and p.id != witch.id]
        prompt = f"你有一瓶毒药，要对其中一名玩家使用吗？如果想使用，请直接返回玩家名字。如果不使用，请回答`不使用`。可选择的玩家有: {living_players_names}"
        system_prompt = "你是女巫。"
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {witch.name} (Witch Poison):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await adapter.chat_completion(request)
            logger.info(f"RESPONSE for {witch.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
            if isinstance(response, dict) and 'choices' in response and response['choices']:
                target_name = response['choices'][0]['message']['content'].strip()
                if target_name != '不使用' and target_name in living_players_names:
                    game_state.night_events["poisoned"] = target_name
                    game_state.witch_has_poison = False
                    game_state.game_log.append(f"女巫使用了毒药。")
        except Exception as e:
            logger.error(f"LLM call failed for {witch.name} poison decision: {e}")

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
    prompt_context += "到目前为止的游戏日志如下:\n" + "\n".join([f"- {log}" for log in game_state.game_log])
    prompt_context += f"\n\n请根据你的身份（{player_to_speak.role}）和以上信息，以{player_to_speak.name}的身份进行发言。记住：你是{player_to_speak.name}，不要说你是其他人。目标是帮助你的阵营获胜。请直接输出你的发言内容，开头可以说'大家好，我是{player_to_speak.name}'。"
    
    request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt_context)], system=system_prompt)
    logger.info(f"PROMPT for {player_to_speak.name} (Speech):\n{prompt_context}")
    try:
        adapter = llm_info['adapter']
        response = await adapter.chat_completion(request)
        logger.info(f"RESPONSE for {player_to_speak.name}:\n{json.dumps(response, ensure_ascii=False, indent=2)}")
        if isinstance(response, dict) and 'choices' in response and response['choices']:
            speech = response['choices'][0]['message']['content'].strip()
            game_state.game_log.append(f"{player_to_speak.name}: {speech}")
        else: 
            game_state.game_log.append(f"{player_to_speak.name}: (发言生成失败)")
    except Exception as e:
        game_state.game_log.append(f"{player_to_speak.name}: (发言时出现错误: {str(e)})")
        logger.error(f"LLM call failed for {player_to_speak.name}: {e}")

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
        prompt = f"根据今天的发言，你认为谁最可能是狼人？\n游戏日志如下:\n"
        prompt += "\n".join([f"- {log}" for log in game_state.game_log])
        prompt += f"\n\n请从以下存活玩家中投票: {living_player_names}。请只返回你投票的玩家名字。"
        request = ChatCompletionRequest(provider=llm_info['config']['provider'], api_url=llm_info['config']['apiUrl'], api_key=llm_info['config']['apiKey'], model_name=llm_info['config']['modelName'], messages=[Message(role="user", content=prompt)], system=system_prompt)
        logger.info(f"PROMPT for {voter.name} (Vote):\n{prompt}")
        try:
            adapter = llm_info['adapter']
            response = await adapter.chat_completion(request)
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
        return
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

    if not check_game_over():
        game_state.day_number += 1
        game_state.current_phase = "night"
        game_state.game_log.append(f"第{game_state.day_number}天 - 黑夜降临。")
        logger.info("Phase changed to night.")
        await process_night_phase()

# --- Static Content & Assignment Endpoints ---
@app.get("/api/v1/providers", response_model=List[LLMProvider])
def get_providers():
    if not os.path.exists(PROVIDERS_JSON_PATH): return []
    with open(PROVIDERS_JSON_PATH, 'r', encoding='utf-8') as f: return json.load(f)

@app.post("/api/v1/providers")
def save_providers(providers: List[LLMProvider]):
    with open(PROVIDERS_JSON_PATH, 'w', encoding='utf-8') as f: json.dump([p.dict() for p in providers], f, ensure_ascii=False, indent=4)
    return {"message": "Providers saved successfully."}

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