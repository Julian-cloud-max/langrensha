# AI 狼人杀 · AionUI 团队模式重构版 🐺

一个基于 **AionUI Team Mode（法官 = Leader、玩家 = Teammate）** 架构重构的
多模型 AI 狼人杀平台：多个 AI 模型坐在不同座位上，由 AI 法官主持对局，
每个玩家独立思考、独立记忆，中间公共区实时直播全部流程，最终由法官判定胜负。

> 这是原 `langrensha` 项目的重构版：全新后端引擎 + 全新 UI。
> 规则引擎参考开源项目 [AIWolfGame](https://github.com/hikariming/AIWolfGame)（MIT）。

## ✨ 特性

- **法官 = Leader**：法官由独立 AI 模型扮演，负责分发身份牌、主持昼夜流程、
  公布结果、判定胜负，是整局游戏的调度中枢。
- **多模型混战**：支持 DeepSeek、Kimi、通义千问、豆包、OpenAI、OpenRouter、
  Ollama 等一切 OpenAI 兼容接口；每局至少 2 个模型，可自由分配到不同座位。
- **独立思考区**：每个座位是独立 Agent，拥有独立提示词、私密信息和记忆摘要；
  点击任意座位可打开它的思考面板，查看每一次的推理与决策。
- **公共直播区**：圆桌中央实时滚动法官播报、玩家发言、投票、死亡与胜负。
- **完整狼人杀流程**：6/8/9/12 人板子，狼人夜间合议、预言家查验、女巫用药、
  守卫守夜、猎人开枪、白天发言、投票放逐、平票 PK、遗言。
- **胜负判定**：屠边规则——狼人全灭则好人胜；狼人数 ≥ 好人数则狼人胜。
- **历史复盘**：每局结束自动存档，可回看完整事件流与每个玩家的思考记录。

## 🚀 快速开始

```bash
pip install -r requirements.txt
python -m uvicorn backend.main:app --port 8000
```

浏览器打开 <http://127.0.0.1:8000>。

### 使用步骤

1. **配置模型**（设置 → 模型配置）：添加至少 2 个不同模型并点击"测试"，
   状态变为 `success` 即可使用。
2. **分配座位**（设置 → 座位与法官）：选择板子（6/8/9/12 人），
   为每个座位选择模型，并为法官（Leader）选择模型。
3. **开始对局**：点击"保存并开局"，法官自动分发身份牌并开始昼夜循环。
4. **观察**：中央公共区看全场直播；点击任意座位打开独立思考面板；
   对局结束弹窗宣布胜负，可在"历史"中复盘。

## 🎮 板子与规则

| 板子 | 配置 |
|---|---|
| 6 人 | 2 狼 · 1 预言家 · 1 女巫 · 2 村民 |
| 8 人 | 3 狼 · 1 预言家 · 1 女巫 · 3 村民 |
| 9 人 | 3 狼 · 1 预言家 · 1 女巫 · 1 猎人 · 3 村民 |
| 12 人 | 4 狼 · 1 预言家 · 1 女巫 · 1 猎人 · 1 守卫 · 4 村民 |

- 狼人夜间先各自提议，由狼队 Leader 决定最终击杀目标。
- 女巫首夜可自救，解药与毒药各一次，同一晚不能同时使用。
- 守卫不能连续两晚守同一人；被守护者不受狼刀影响。
- 猎人被狼杀或放逐时可开枪（被毒杀不能开枪）。
- 首夜及白天放逐有遗言。
- 平票进入 PK：平票者补充发言后仅对平票者重新投票，仍平票则平安日。

## 🗂️ 目录结构

```
backend/
  main.py       FastAPI 入口：REST + WebSocket + 静态服务
  engine.py     游戏引擎：状态机、规则、法官编排
  agents.py     法官 Agent 与玩家 Agent（提示词、独立思考记录）
  llm.py        OpenAI 兼容客户端
  roles.py      角色与板子配置
  store.py      本地 JSON 持久化
frontend/
  index.html / css/ / js/   全新前端（无构建依赖）
docs/
  ARCHITECTURE.md   AionUI 团队模式映射说明
```

## 🧠 架构设计（与 AionUI Team Mode 的对应关系）

| AionUI Team Mode | 本项目 |
|---|---|
| Lead Agent（调度者） | 法官（Judge Agent） |
| Teammate Agent（成员） | 玩家座位（每个座位一个独立 Agent） |
| 任务板（Task Board） | 引擎的 phase/sub_phase 状态机 |
| 信箱（Mailbox） | 引擎按阶段向指定座位派发行动请求 |
| 共享工作区 | 公共区日志（public_log）与全局游戏状态 |
| 唤醒管线（Wake Pipeline） | 收到任务后加载上下文 → 思考 → 回传结果 |
| Leader 收尾复查 | 法官在每个阶段后播报并决定下一步 |
| 独立记忆 | 每座位独立的 memory_summary + 思考记录 |

详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 📜 开源致谢

- 规则体系与板子配置参考 [AIWolfGame](https://github.com/hikariming/AIWolfGame)（MIT License）
- 多 Agent 编排模式参考 [AionUi](https://github.com/iOfficeAI/AionUi)（Apache-2.0）的 Team Mode
- 原项目仓库：[Julian-cloud-max/langrensha](https://github.com/Julian-cloud-max/langrensha)

