"""游戏引擎：状态机 + 规则 + 法官（Leader）编排。

阶段模型（对应 AionUI Team Mode 的任务板）：
    lobby -> role_deal -> night -> day -> vote -> finished
每个阶段由法官（Leader）播报开场，引擎按规则向对应座位派发任务，
玩家（Teammate）独立思考后回传结果；所有事件写入公共区日志。
"""

import asyncio
import json
import logging
import random
from datetime import datetime

from . import store
from .agents import Agent, JudgeAgent
from .roles import BOARDS, ROLE_INFO, build_role_list

logger = logging.getLogger(__name__)


def _now():
    return datetime.now().strftime("%H:%M:%S")


class GameEngine:
    def __init__(self, providers, seats_config, judge_config, board_id):
        board = BOARDS.get(str(board_id))
        if not board:
            raise ValueError(f"未知板子: {board_id}")
        if len(seats_config) != sum(board["roles"].values()):
            raise ValueError("座位数量与板子人数不一致")

        self.board = board
        self.board_id = str(board_id)
        self.providers = providers
        self.provider_map = {p["id"]: p for p in providers}
        self.seats = []
        self.judge_seat = None
        self.agents = {}
        self.judge_agent = None

        self.state = {
            "id": f"game_{int(datetime.now().timestamp())}",
            "status": "lobby",
            "board": {"id": self.board_id, "name": board["name"]},
            "phase": "lobby",
            "sub_phase": "",
            "day": 0,
            "public_log": [],
            "wolf_channel": [],
            "winner": None,
            "winner_name": None,
            "created_at": datetime.now().isoformat(),
            "started_at": None,
            "ended_at": None,
        }
        self._seq = 0
        self._memory_cursor = 0
        self._speed = 1.0
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # 初始不暂停
        self._task = None
        self._emit = None
        self._lock = asyncio.Lock()

        self._build_seats(seats_config, judge_config)

    # ---------- 初始化 ----------

    def _build_seats(self, seats_config, judge_config):
        for i, cfg in enumerate(seats_config, start=1):
            provider = self.provider_map.get(cfg["provider_id"])
            if not provider:
                raise ValueError(f"座位 {i} 的模型不存在")
            seat = {
                "seat": i,
                "name": cfg.get("name") or f"{i}号位",
                "provider_id": provider["id"],
                "model": provider.get("model") or provider.get("model_name", ""),
                "provider_label": provider.get("label") or provider.get("provider") or provider.get("model", ""),
                "role": None,
                "role_name": None,
                "faction": None,
                "emoji": "🪑",
                "is_alive": True,
                "status": "idle",
                "secrets": "",
                "seer_checks": [],
                "witch": {"medicine": True, "poison": True},
                "guard_last": None,
                "hunter_shot": False,
                "death_announced": False,
                "memory": "",
                "thinking": [],
                "killed_by": None,
            }
            self.seats.append(seat)

        judge_provider = self.provider_map.get(judge_config["provider_id"])
        if not judge_provider:
            raise ValueError("法官的模型不存在")
        self.judge_seat = {
            "seat": 0,
            "name": "法官",
            "provider_id": judge_provider["id"],
            "model": judge_provider.get("model") or judge_provider.get("model_name", ""),
            "provider_label": judge_provider.get("label") or judge_provider.get("provider") or judge_provider.get("model", ""),
            "emoji": "⚖️",
            "thinking": [],
        }

    def set_emit(self, fn):
        self._emit = fn

    async def broadcast(self):
        if self._emit:
            await self._emit(self.snapshot())

    def snapshot(self):
        return {
            **self.state,
            "judge": self.judge_seat,
            "seats": self.seats,
            "speed": self._speed,
            "paused": not self._pause_event.is_set(),
        }

    # ---------- 工具 ----------

    def phase_cn(self):
        phase = self.state["phase"]
        sub = self.state["sub_phase"]
        mapping = {
            "lobby": "准备中",
            "role_deal": "分发身份",
            "night": {
                "guard": "守卫守夜",
                "wolf": "狼人行动",
                "seer": "预言家查验",
                "witch": "女巫行动",
                "resolve": "夜晚结算",
            },
            "day": {
                "reveal": "公布死讯",
                "speech": "白天发言",
                "vote": "白天投票",
                "tiebreak": "平票 PK",
                "banish": "放逐结算",
            },
            "finished": "对局结束",
        }
        val = mapping.get(phase, phase)
        if isinstance(val, dict):
            return val.get(sub, phase)
        return val

    async def _sleep(self, sec):
        while not self._pause_event.is_set():
            await asyncio.sleep(0.3)
        await asyncio.sleep(max(sec / max(self._speed, 0.1), 0.05))

    async def _log(self, type_, seat_id, content, channel="public"):
        self._seq += 1
        entry = {
            "seq": self._seq,
            "time": _now(),
            "type": type_,
            "seat": seat_id,
            "content": content,
        }
        if channel == "wolf":
            self.state["wolf_channel"].append(entry)
        else:
            self.state["public_log"].append(entry)
        await self.broadcast()

    async def _judge(self, scene, extra=""):
        text = await self.judge_agent.announce(self, scene, extra)
        await self._log("judge", 0, text)

    def _seat_by_name(self, name):
        for s in self.seats:
            if s["name"] == name:
                return s
        return None

    async def _set_phase(self, phase, sub=""):
        self.state["phase"] = phase
        self.state["sub_phase"] = sub
        await self.broadcast()

    # ---------- 生命周期 ----------

    async def start(self):
        async with self._lock:
            if self.state["status"] != "lobby":
                raise RuntimeError("对局已开始")
            self._deal_roles()
            self.state["status"] = "running"
            self.state["phase"] = "role_deal"
            self.state["day"] = 1
            self.state["started_at"] = datetime.now().isoformat()
            self.state["ended_at"] = None
            self.state["public_log"] = []
            self.state["wolf_channel"] = []
            self._seq = 0
            self._memory_cursor = 0
            self._init_agents()
            await self.broadcast()
        self._task = asyncio.create_task(self._run())

    def _deal_roles(self):
        roles = build_role_list(self.board_id)
        random.shuffle(roles)
        for seat, role in zip(self.seats, roles):
            info = ROLE_INFO[role]
            seat["role"] = role
            seat["role_name"] = info["name"]
            seat["faction"] = info["faction"]
            seat["emoji"] = info["emoji"]
            seat["is_alive"] = True
            seat["status"] = "idle"
            seat["secrets"] = f"你的身份是「{info['name']}」，阵营：{'狼人' if info['faction'] == 'wolf' else '好人'}。"
            seat["seer_checks"] = []
            seat["witch"] = {"medicine": True, "poison": True}
            seat["guard_last"] = None
            seat["hunter_shot"] = False
            seat["death_announced"] = False
            seat["memory"] = ""
            seat["thinking"] = []
            seat["killed_by"] = None

        # 狼人彼此知道队友
        wolves = [s for s in self.seats if s["role"] == "werewolf"]
        wolf_names = [s["name"] for s in wolves]
        for s in wolves:
            mates = [n for n in wolf_names if n != s["name"]]
            s["secrets"] += " 你的狼人同伴：" + ("、".join(mates) if mates else "（你是唯一的狼人）") + "。"

    def _init_agents(self):
        self.agents = {}
        for seat in self.seats:
            provider = self.provider_map[seat["provider_id"]]
            self.agents[seat["seat"]] = Agent(seat, provider)
        self.judge_agent = JudgeAgent(self.judge_seat, self.provider_map[self.judge_seat["provider_id"]])

    def pause(self):
        self._pause_event.clear()
        self.state["paused"] = True

    def resume(self):
        self._pause_event.set()
        self.state["paused"] = False

    def set_speed(self, speed):
        self._speed = max(0.5, min(float(speed), 10.0))

    def stop(self):
        if self._task:
            self._task.cancel()
        self.state["status"] = "lobby"
        self.state["phase"] = "lobby"

    async def reset(self):
        if self._task:
            self._task.cancel()
        self.state["status"] = "lobby"
        self.state["phase"] = "lobby"
        self.state["day"] = 0
        self.state["public_log"] = []
        self.state["wolf_channel"] = []
        self.state["winner"] = None
        self.state["winner_name"] = None
        self.state["ended_at"] = None
        for seat in self.seats:
            seat["role"] = None
            seat["role_name"] = None
            seat["faction"] = None
            seat["emoji"] = "🪑"
            seat["is_alive"] = True
            seat["status"] = "idle"
            seat["secrets"] = ""
            seat["seer_checks"] = []
            seat["witch"] = {"medicine": True, "poison": True}
            seat["guard_last"] = None
            seat["hunter_shot"] = False
            seat["death_announced"] = False
            seat["memory"] = ""
            seat["thinking"] = []
            seat["killed_by"] = None
        await self.broadcast()

    # ---------- 主循环 ----------

    async def _run(self):
        try:
            await self._judge("start", "夜幕即将降临，身份已分发完毕。")
            await self._log("system", None, "身份牌已分发。每个玩家的身份与私密信息可在其座位面板查看。")
            await self._sleep(1.0)
            while self.state["status"] == "running":
                await self._night_phase()
                if self.state["status"] != "running":
                    break
                await self._day_phase()
        except asyncio.CancelledError:
            logger.info("游戏循环被取消")
        except Exception as exc:  # noqa: BLE001
            logger.exception("游戏循环异常")
            await self._log("system", None, f"对局异常中断：{exc}")
            self.state["status"] = "finished"
            await self._save_history()
            await self.broadcast()

    # ---------- 夜晚 ----------

    async def _night_phase(self):
        await self._set_phase("night", "guard")
        await self._judge("night", f"第 {self.state['day']} 夜，请所有角色行动。")
        await self._sleep(1.2)

        night = {
            "guard_target": None,
            "victim": None,
            "victim_saved": False,
            "poison_target": None,
        }

        # 1. 守卫
        guard = self._alive_role("guard")
        if guard:
            agent = self.agents[guard["seat"]]
            guard["status"] = "thinking"
            await self.broadcast()
            target = await agent.guard(self)
            guard["status"] = "idle"
            guard["guard_last"] = target
            night["guard_target"] = target
            await self._log("system", guard["seat"], f"守卫选择守护了「{target}」。（仅观察者可见）")
            await self._sleep(0.8)

        # 2. 狼人：提议 + 决策
        await self._set_phase("night", "wolf")
        wolves = [s for s in self.seats if s["role"] == "werewolf" and s["is_alive"]]
        if wolves:
            proposals = {}
            for wolf in wolves:
                agent = self.agents[wolf["seat"]]
                wolf["status"] = "thinking"
                await self.broadcast()
                target, reason = await agent.propose_kill(self)
                wolf["status"] = "idle"
                proposals[wolf["name"]] = {"target": target, "reason": reason}
                await self._log(
                    "wolf",
                    wolf["seat"],
                    f"{wolf['name']} 提议击杀「{target}」：{reason or '无理由'}",
                    channel="wolf",
                )
                await self._sleep(0.8)
            leader = wolves[0]
            leader["status"] = "thinking"
            await self.broadcast()
            final = await self.agents[leader["seat"]].decide_kill(self, proposals)
            leader["status"] = "idle"
            night["victim"] = final
            await self._log(
                "wolf",
                leader["seat"],
                f"狼人最终决定击杀「{final}」。",
                channel="wolf",
            )
            await self._sleep(0.8)

        # 3. 预言家
        await self._set_phase("night", "seer")
        seer = self._alive_role("seer")
        if seer:
            agent = self.agents[seer["seat"]]
            seer["status"] = "thinking"
            await self.broadcast()
            target = await agent.check(self)
            seer["status"] = "idle"
            target_seat = self._seat_by_name(target)
            if target_seat:
                is_wolf = target_seat["faction"] == "wolf"
                seer["seer_checks"].append({"target": target, "is_wolf": is_wolf, "day": self.state["day"]})
                seer["secrets"] += f"\n第{self.state['day']}晚查验：{target} 是{'狼人' if is_wolf else '好人'}。"
                await self._log("system", seer["seat"], f"预言家查验了「{target}」：{'狼人' if is_wolf else '好人'}。（仅观察者可见）")
            await self._sleep(0.8)

        # 4. 女巫
        await self._set_phase("night", "witch")
        witch = self._alive_role("witch")
        if witch:
            agent = self.agents[witch["seat"]]
            witch["status"] = "thinking"
            await self.broadcast()
            victim = night["victim"]
            can_self_save = self.state["day"] == 1
            if (
                victim
                and witch["witch"]["medicine"]
                and (victim != witch["name"] or can_self_save)
            ):
                use = await agent.antidote(self, victim)
                if use:
                    night["victim_saved"] = True
                    witch["witch"]["medicine"] = False
                    witch["secrets"] += f"\n第{self.state['day']}晚使用解药救了「{victim}」。"
                    await self._log("system", witch["seat"], f"女巫使用了解药。（仅观察者可见）")
                    await self._sleep(0.6)
            if witch["witch"]["poison"] and not night["victim_saved"]:
                poison = await agent.poison(self)
                if poison:
                    night["poison_target"] = poison
                    witch["witch"]["poison"] = False
                    witch["secrets"] += f"\n第{self.state['day']}晚使用毒药毒杀「{poison}」。"
                    await self._log("system", witch["seat"], f"女巫使用了毒药。（仅观察者可见）")
                    await self._sleep(0.6)
            witch["status"] = "idle"

        # 5. 结算
        await self._set_phase("night", "resolve")
        deaths = []
        if night["poison_target"]:
            deaths.append(self._kill_by_name(night["poison_target"], "poison"))
        if night["victim"] and not night["victim_saved"] and night["victim"] != night["guard_target"]:
            deaths.append(self._kill_by_name(night["victim"], "attack"))
        elif night["victim"]:
            await self._log("system", None, "狼人的袭击被化解，无人死于狼刀。")

        self.state["night_deaths"] = [d["name"] for d in deaths if d]
        await self._sleep(0.8)

    def _alive_role(self, role):
        for s in self.seats:
            if s["role"] == role and s["is_alive"]:
                return s
        return None

    def _kill_by_name(self, name, cause):
        seat = self._seat_by_name(name)
        if not seat or not seat["is_alive"]:
            return None
        seat["is_alive"] = False
        seat["status"] = "dead"
        seat["killed_by"] = cause
        seat["death_announced"] = False
        return seat

    async def _handle_hunter(self, seat):
        if seat["role"] != "hunter" or seat["hunter_shot"]:
            return
        if seat["killed_by"] not in ("attack", "banish"):
            return
        seat["hunter_shot"] = True
        target = await self.agents[seat["seat"]].hunter_shoot(self)
        if target:
            target_seat = self._seat_by_name(target)
            if target_seat and target_seat["is_alive"]:
                self._kill_by_name(target, "gun")
                await self._log("system", seat["seat"], f"猎人开枪带走了「{target}」！")
                target_seat["death_announced"] = True
                words = await self.agents[target_seat["seat"]].last_words(self)
                await self._log("speech", target_seat["seat"], f"{target_seat['name']} 的遗言：{words}")

    # ---------- 白天 ----------

    async def _day_phase(self):
        await self._set_phase("day", "reveal")
        deaths = [s for s in self.seats if not s["is_alive"] and not s["death_announced"]]
        if deaths:
            for seat in deaths:
                seat["death_announced"] = True
                cause = {
                    "attack": "被狼人杀害",
                    "poison": "被毒杀",
                    "gun": "被猎人带走",
                }.get(seat["killed_by"], "被淘汰")
                await self._log("death", seat["seat"], f"天亮了，{seat['name']} {cause}。")
                await self._handle_hunter(seat)
                words = await self.agents[seat["seat"]].last_words(self)
                await self._log("speech", seat["seat"], f"{seat['name']} 的遗言：{words}")
            await self._sleep(1.0)
        else:
            await self._log("system", None, "天亮了，昨夜是平安夜。")

        await self._judge("day", "请各位玩家开始发言。")
        if await self._check_winner():
            return

        # 发言
        await self._set_phase("day", "speech")
        alive = [s for s in self.seats if s["is_alive"]]
        start = random.randrange(len(alive))
        order = alive[start:] + alive[:start]
        for seat in order:
            seat["status"] = "speaking"
            await self.broadcast()
            text = await self.agents[seat["seat"]].speak(self)
            seat["status"] = "idle"
            await self._log("speech", seat["seat"], f"{seat['name']}：{text}")
            await self._sleep(1.0)

        await self._update_memories()
        if await self._check_winner():
            return

        # 投票
        await self._set_phase("day", "vote")
        await self._judge("vote", "发言结束，请所有存活玩家投票。")
        votes = await self._collect_votes()
        eliminated, tied = self._resolve_votes(votes)
        if not eliminated and tied:
            eliminated = await self._resolve_tie(tied)
        if eliminated:
            seat = self._seat_by_name(eliminated)
            if seat:
                seat["is_alive"] = False
                seat["status"] = "dead"
                seat["killed_by"] = "banish"
                seat["death_announced"] = True
                await self._log("death", seat["seat"], f"{seat['name']} 被投票放逐。")
                await self._handle_hunter(seat)
                words = await self.agents[seat["seat"]].last_words(self)
                await self._log("speech", seat["seat"], f"{seat['name']} 的遗言：{words}")
        else:
            await self._log("system", None, "本轮无人被放逐。")

        await self._update_memories()
        if await self._check_winner():
            return

        self.state["day"] += 1
        await self._set_phase("night", "")
        await self._judge("night", f"第 {self.state['day']} 夜降临。")
        await self._sleep(1.0)

    async def _collect_votes(self):
        votes = {}
        alive = [s for s in self.seats if s["is_alive"]]
        for seat in alive:
            seat["status"] = "voting"
            await self.broadcast()
            target = await self.agents[seat["seat"]].vote(self)
            seat["status"] = "idle"
            votes[seat["name"]] = target
            await self._log("vote", seat["seat"], f"{seat['name']} 投票给「{target}」。")
            await self._sleep(0.6)
        return votes

    def _resolve_votes(self, votes, candidates=None):
        if candidates is None:
            candidates = [s["name"] for s in self.seats if s["is_alive"]]
        counts = {}
        for target in votes.values():
            if target in candidates:
                counts[target] = counts.get(target, 0) + 1
        if not counts:
            return None
        top = max(counts.values())
        top_names = [n for n, c in counts.items() if c == top]
        if len(top_names) == 1:
            return top_names[0], []
        return None, top_names

    async def _resolve_tie(self, tied):
        await self._set_phase("day", "tiebreak")
        await self._log("system", None, f"平票！{ '、'.join(tied) } 进入 PK 发言。")
        for name in tied:
            seat = self._seat_by_name(name)
            if seat and seat["is_alive"]:
                text = await self.agents[seat["seat"]].speak(self)
                await self._log("speech", seat["seat"], f"{seat['name']}（PK）：{text}")
                await self._sleep(0.8)
        await self._judge("vote_result", "PK 结束，请重新投票（仅限 PK 玩家）。")
        alive = [s for s in self.seats if s["is_alive"]]
        votes = {}
        for seat in alive:
            seat["status"] = "voting"
            await self.broadcast()
            target = await self.agents[seat["seat"]].vote(self, candidates=tied)
            seat["status"] = "idle"
            votes[seat["name"]] = target
            await self._log("vote", seat["seat"], f"{seat['name']} 投票给「{target}」。（PK）")
            await self._sleep(0.6)
        eliminated, _ = self._resolve_votes(votes, candidates=tied)
        return eliminated

    # ---------- 记忆与胜负 ----------

    async def _update_memories(self):
        events = [e["content"] for e in self.state["public_log"][self._memory_cursor:]]
        if not events:
            return
        for seat in self.seats:
            if seat["is_alive"]:
                await self.agents[seat["seat"]].update_memory(self, events)
        self._memory_cursor = len(self.state["public_log"])
        await self.broadcast()

    async def _check_winner(self):
        alive = [s for s in self.seats if s["is_alive"]]
        wolves = [s for s in alive if s["faction"] == "wolf"]
        good = [s for s in alive if s["faction"] == "good"]
        winner = None
        if not wolves:
            winner = "good"
        elif len(wolves) >= len(good):
            winner = "wolf"
        if not winner:
            return False

        self.state["status"] = "finished"
        self.state["phase"] = "finished"
        self.state["winner"] = winner
        self.state["winner_name"] = "狼人阵营" if winner == "wolf" else "好人阵营"
        self.state["ended_at"] = datetime.now().isoformat()
        await self._judge("winner", f"本局获胜方：{self.state['winner_name']}。")
        await self._log("system", None, f"游戏结束！{self.state['winner_name']}获胜！")
        await self._save_history()
        await self.broadcast()
        return True

    async def _save_history(self):
        record = {
            "id": self.state["id"],
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "board": self.state["board"]["name"],
            "winner": self.state["winner"],
            "winner_name": self.state["winner_name"],
            "rounds": self.state["day"],
            "messages": len(self.state["public_log"]),
            "players": [
                {
                    "name": s["name"],
                    "role": s["role"],
                    "role_name": s["role_name"],
                    "faction": s["faction"],
                    "is_alive": s["is_alive"],
                    "model": s["model"],
                }
                for s in self.seats
            ],
            "log": [e["content"] for e in self.state["public_log"]],
            "thinking": {s["name"]: s["thinking"] for s in self.seats},
            "created_at": self.state["created_at"],
            "ended_at": self.state["ended_at"],
        }
        history = store.load_history()
        history.insert(0, record)
        store.save_history(history[:50])
