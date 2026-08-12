"""玩家 Agent 与法官 Agent。

设计参考 AionUI Team Mode：
- 法官（Judge）= Leader：负责播报、拆解阶段任务、收集结果、宣布胜负；
- 玩家（Player）= Teammate：独立上下文与记忆，收到"唤醒"后行动；
- 每个 Agent 的提示词、思考、回复都会记录到自己的思考区（thinking log）。
"""

import logging
import random
from datetime import datetime

from . import llm
from .roles import ROLE_INFO

logger = logging.getLogger(__name__)


def _now():
    return datetime.now().strftime("%H:%M:%S")


def _split_blocks(text: str) -> dict:
    """解析模型输出的结构化内容。

    期望格式：
        思考：<内心推理>
        发言：<公开发言>  或  行动：<动作>  或  遗言：<遗言>
        理由：<一句话理由>（可选）
    模型不按格式输出时，把全文作为主要输出。
    """
    blocks = {}
    current = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for key in ("思考", "发言", "行动", "理由", "遗言"):
            if line.startswith(f"{key}：") or line.startswith(f"{key}:"):
                current = key
                blocks[key] = line.split("：", 1)[-1].split(":", 1)[-1].strip()
                break
        else:
            if current:
                blocks[current] += "\n" + line
    return blocks


class Agent:
    """通用 Agent：持有一个座位（或法官位）的配置与上下文。"""

    def __init__(self, seat: dict, provider: dict):
        self.seat = seat
        self.provider = provider

    # ---------- 底层调用 ----------

    async def call(self, system: str, prompt: str, kind: str, temperature: float = 0.8):
        """调用模型并记录到思考区。"""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        try:
            result = await llm.chat_completion(self.provider, messages, temperature=temperature)
            content, reasoning = result["content"], result["reasoning"]
        except Exception as exc:  # noqa: BLE001
            logger.error("Agent %s 调用失败: %s", self.seat.get("name"), exc)
            content, reasoning = "", ""

        self._record(kind, prompt, reasoning, content)
        return content, reasoning

    def _record(self, kind: str, prompt: str, reasoning: str, response: str):
        entry = {
            "time": _now(),
            "kind": kind,
            "prompt": prompt,
            "reasoning": reasoning,
            "response": response,
        }
        self.seat.setdefault("thinking", []).append(entry)
        # 思考区最多保留 200 条，避免前端数据过大
        if len(self.seat["thinking"]) > 200:
            self.seat["thinking"] = self.seat["thinking"][-200:]

    async def structured(self, system: str, prompt: str, kind: str) -> dict:
        content, _reasoning = await self.call(system, prompt, kind)
        blocks = _split_blocks(content)
        blocks.setdefault("thinking_text", content)
        return blocks

    # ---------- 公共上下文 ----------

    def _system_prompt(self):
        role_key = self.seat.get("role")
        info = ROLE_INFO.get(role_key, {})
        secrets = self.seat.get("secrets") or ""
        goal = (
            "与狼队友配合，隐藏身份并消灭好人"
            if info.get("faction") == "wolf"
            else "找出所有狼人并保护自己"
        )
        return (
            f"你是玩家「{self.seat.get('name')}」，在 AI 狼人杀对局中扮演「{info.get('name', role_key)}」。\n"
            f"阵营目标：{goal}。\n"
            f"你只能以「{self.seat.get('name')}」的身份发言，绝不能暴露你是 AI 或说出其他玩家的模型信息。\n"
            f"{secrets}\n"
            "请先进行内心推理（不会公开），再输出行动。"
        )

    def _public_context(self, game):
        alive = [s["name"] for s in game.seats if s["is_alive"]]
        tail = "\n".join(
            f"[{e['time']}] {e['content']}"
            for e in game.state["public_log"][-24:]
        )
        return (
            f"当前：第 {game.state['day']} 天，阶段 {game.phase_cn()}。\n"
            f"存活玩家：{'、'.join(alive)}\n"
            f"最近公开信息：\n{tail}\n"
            f"你的记忆摘要：\n{self.seat.get('memory') or '（暂无）'}"
        )

    # ---------- 玩家动作 ----------

    async def speak(self, game):
        prompt = (
            self._public_context(game)
            + "\n\n现在是你的发言轮次。请分析局势并公开发言（不超过 150 字，口语化、符合身份）。\n"
            "必须按以下格式输出：\n"
            "思考：<你的内心推理>\n"
            "发言：<你的公开发言>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "发言")
        return (blocks.get("发言") or "").strip() or "（本轮沉默）"

    async def vote(self, game, candidates=None):
        candidates = candidates or [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n现在是投票阶段。请判断谁最可能是狼人并投票。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "投票")
        target = (blocks.get("行动") or "").strip()
        if target not in candidates:
            # 提取失败则随机投一个，保证流程不中断
            target = random.choice(candidates) if candidates else None
        return target

    async def propose_kill(self, game):
        candidates = [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n夜晚，狼人阵营需要选择一名玩家击杀。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：目标：<玩家名>\n"
            "理由：<一句话理由>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "狼人提议")
        target = (blocks.get("行动") or "").strip()
        reason = (blocks.get("理由") or "").strip()
        if "目标：" in target:
            target = target.split("目标：", 1)[1].strip()
        if target not in candidates:
            target = random.choice(candidates) if candidates else None
        return target, reason

    async def decide_kill(self, game, proposals):
        summary = "\n".join(
            f"- {name}：提议击杀 {info.get('target')}，理由：{info.get('reason')}"
            for name, info in proposals.items()
        )
        candidates = [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n你是狼人阵营的决策者。同伴提议如下：\n{summary}\n"
            f"请综合判断后确定最终击杀目标。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "狼人决策")
        target = (blocks.get("行动") or "").strip()
        if target not in candidates:
            target = random.choice(candidates) if candidates else None
        return target

    async def check(self, game):
        candidates = [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n你是预言家，今晚可以查验一名玩家。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "查验")
        target = (blocks.get("行动") or "").strip()
        if target not in candidates:
            target = random.choice(candidates) if candidates else None
        return target

    async def antidote(self, game, victim):
        prompt = (
            self._public_context(game)
            + f"\n\n今晚狼人袭击了 {victim}。你有一瓶解药，是否使用？（若你是被袭击者，仅首夜可自救）\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：使用解药 或 行动：不使用"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "女巫解药")
        action = (blocks.get("行动") or "").strip()
        return "使用" in action or "是" in action

    async def poison(self, game):
        candidates = [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n你还有一瓶毒药，可以选择毒杀一名玩家或不用。可选对象：{'、'.join(candidates)}，不用则回答「不使用」。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名> 或 行动：不使用"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "女巫毒药")
        target = (blocks.get("行动") or "").strip()
        if target in ("不使用", "不用", "不"):
            return None
        if target not in candidates:
            return None
        return target

    async def guard(self, game):
        last = self.seat.get("guard_last")
        candidates = [
            s["name"]
            for s in game.seats
            if s["is_alive"] and s["name"] != (last or "")
        ]
        prompt = (
            self._public_context(game)
            + f"\n\n你是守卫，今晚选择守护一名玩家（不能与上一晚 {last or '无'} 相同）。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "守卫守人")
        target = (blocks.get("行动") or "").strip()
        if target not in candidates:
            target = random.choice(candidates) if candidates else None
        return target

    async def hunter_shoot(self, game):
        candidates = [s["name"] for s in game.seats if s["is_alive"] and s["seat"] != self.seat["seat"]]
        prompt = (
            self._public_context(game)
            + f"\n\n你被淘汰了！作为猎人，你可以开枪带走一名玩家，或不开枪。可选对象：{'、'.join(candidates)}。\n"
            "必须按以下格式输出：\n"
            "思考：<你的推理>\n"
            "行动：<玩家名> 或 行动：不开枪"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "猎人开枪")
        target = (blocks.get("行动") or "").strip()
        if target in ("不开枪", "不使用", "不"):
            return None
        if target not in candidates:
            return None
        return target

    async def last_words(self, game):
        prompt = (
            self._public_context(game)
            + "\n\n你被淘汰了，请留下遗言（不超过 100 字）。\n"
            "必须按以下格式输出：\n"
            "思考：<你的内心推理>\n"
            "遗言：<遗言内容>"
        )
        blocks = await self.structured(self._system_prompt(), prompt, "遗言")
        return (blocks.get("遗言") or "").strip() or "（无遗言）"

    async def update_memory(self, game, events: list):
        if not events:
            return
        summary = "\n".join(events)
        prompt = (
            f"你之前的记忆摘要：\n{self.seat.get('memory') or '（暂无）'}\n\n"
            f"自上次更新以来发生的新事件：\n{summary}\n\n"
            "请基于新事件更新你的记忆：包括你对局势的判断、对其他玩家身份的怀疑、"
            "以及你下一步的策略。直接输出更新后的记忆摘要，不要输出「思考：」或「发言：」标记。"
        )
        system = self._system_prompt() + "\n现在是记忆更新阶段。"
        content, _ = await self.call(system, prompt, "记忆更新")
        if content:
            self.seat["memory"] = content


class JudgeAgent(Agent):
    """法官（Leader）Agent：负责每个阶段的开场、播报与总结。"""

    async def announce(self, game, scene: str, extra: str = ""):
        scene_text = {
            "start": "对局开始，分发身份牌",
            "night": "夜晚降临",
            "night_result": "夜晚结算",
            "day": "天亮公布结果",
            "speech": "白天发言",
            "vote": "投票",
            "vote_result": "投票结算",
            "winner": "宣布胜负",
        }.get(scene, scene)
        alive = [s["name"] for s in game.seats if s["is_alive"]]
        tail = "\n".join(f"[{e['time']}] {e['content']}" for e in game.state["public_log"][-10:])
        prompt = (
            f"你是 AI 狼人杀对局的法官。当前场景：{scene_text}。\n"
            f"存活玩家：{'、'.join(alive)}。\n"
            f"最近事件：\n{tail}\n"
            f"{extra}\n"
            "请以法官身份说一段简短、有氛围感的中文旁白（不超过 80 字），"
            "只输出旁白内容，不要输出「思考：」等标记。"
        )
        system = "你是公正、威严且略带神秘感的狼人杀法官。你负责主持对局、公布结果。"
        content, _ = await self.call(system, prompt, "法官播报")
        return content.strip() or "（法官沉默）"
