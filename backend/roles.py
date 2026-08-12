"""角色与板子配置。

角色体系和板子规则参考开源项目 AIWolfGame（MIT License，
https://github.com/hikariming/AIWolfGame），并按本项目做了精简：
- 6/8/9/12 人板子
- 角色：狼人 / 村民 / 预言家 / 女巫 / 猎人 / 守卫
- 胜负条件：屠边（狼人全部出局则好人胜；狼人数 >= 好人数则狼人胜）
"""

ROLE_INFO = {
    "werewolf": {
        "name": "狼人",
        "faction": "wolf",
        "emoji": "🐺",
        "desc": "夜晚与狼队友商量并击杀一名玩家；白天伪装成好人发言投票。",
    },
    "villager": {
        "name": "村民",
        "faction": "good",
        "emoji": "🧑",
        "desc": "没有特殊技能，白天靠发言和投票找出狼人。",
    },
    "seer": {
        "name": "预言家",
        "faction": "good",
        "emoji": "🔮",
        "desc": "每晚可以查验一名存活玩家，判断对方是狼人还是好人。",
    },
    "witch": {
        "name": "女巫",
        "faction": "good",
        "emoji": "🧪",
        "desc": "拥有一瓶解药和一瓶毒药，各限使用一次；同一晚不能同时使用两种药。",
    },
    "hunter": {
        "name": "猎人",
        "faction": "good",
        "emoji": "🏹",
        "desc": "被狼人杀害或被投票放逐时可以开枪带走一名玩家（被毒杀不能开枪）。",
    },
    "guard": {
        "name": "守卫",
        "faction": "good",
        "emoji": "🛡️",
        "desc": "每晚守护一名玩家免于狼刀，不能连续两晚守护同一人。",
    },
}

BOARDS = {
    "6": {
        "name": "6 人·速推局",
        "desc": "节奏最快，适合新手观察",
        "roles": {"werewolf": 2, "seer": 1, "witch": 1, "villager": 2},
    },
    "8": {
        "name": "8 人·进阶局",
        "desc": "三狼三民，基础神职",
        "roles": {"werewolf": 3, "seer": 1, "witch": 1, "villager": 3},
    },
    "9": {
        "name": "9 人·标准局（预女猎）",
        "desc": "最流行的标准板子",
        "roles": {"werewolf": 3, "seer": 1, "witch": 1, "hunter": 1, "villager": 3},
    },
    "12": {
        "name": "12 人·守卫局（预女猎守）",
        "desc": "多一个守卫，博弈更丰富",
        "roles": {"werewolf": 4, "seer": 1, "witch": 1, "hunter": 1, "guard": 1, "villager": 4},
    },
}


def build_role_list(board_id: str):
    """根据板子 ID 生成角色列表（乱序由引擎负责）。"""
    board = BOARDS.get(str(board_id))
    if not board:
        raise ValueError(f"未知板子: {board_id}")
    roles = []
    for role, count in board["roles"].items():
        roles.extend([role] * count)
    return roles

