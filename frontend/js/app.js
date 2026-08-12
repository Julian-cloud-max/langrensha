/* AI 狼人杀 · 前端逻辑（无构建依赖，纯原生 JS） */

const PRESETS = {
  deepseek: { provider: "deepseek", label: "DeepSeek", api_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  openai: { provider: "openai", label: "OpenAI", api_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  kimi: { provider: "kimi", label: "Kimi (Moonshot)", api_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
  qwen: { provider: "qwen", label: "通义千问", api_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  doubao: { provider: "doubao", label: "豆包 (火山方舟)", api_url: "https://ark.cn-beijing.volces.com/api/v3", model: "doubao-seed-1-6-250615" },
  openrouter: { provider: "openrouter", label: "OpenRouter", api_url: "https://openrouter.ai/api/v1", model: "deepseek/deepseek-chat" },
  ollama: { provider: "ollama", label: "Ollama 本地", api_url: "http://localhost:11434/v1", model: "qwen2.5:14b" },
  zhipu: { provider: "zhipu", label: "智谱 GLM", api_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-flash" },
  custom: { provider: "custom", label: "自定义 (OpenAI 兼容)", api_url: "", model: "" },
};

const STATUS_TEXT = { idle: "存活", thinking: "思考中", speaking: "发言中", voting: "投票中", dead: "已淘汰" };
const FEED_ICON = { judge: "⚖️", system: "📢", speech: "💬", night: "🌙", vote: "🗳️", death: "💀", win: "🏆" };

const state = {
  view: "setup",
  setupTab: "providers",
  providers: [],
  boards: {},
  seatsCfg: null,
  history: [],
  game: null,
  lastSeq: 0,
  gameId: null,
  winnerShown: null,
  selectedSeat: null,
  drawerTab: "secret",
  showRoles: true,
  speed: 1,
  newProvider: { ...PRESETS.deepseek, id: null, api_key: "", status: "untested", temperature: 0.8 },
  ws: null,
  wsRetry: null,
};

const $ = (sel, root = document) => root.querySelector(sel);

async function api(path, options = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || data.message || `请求失败 (${resp.status})`);
  }
  return data;
}

function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = `toast ${isError ? "error" : ""}`;
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), 3200);
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

// ---------- 初始化 ----------

async function init() {
  bindNav();
  bindWs();
  await refreshAll();
  render();
}

function bindNav() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.view = btn.dataset.view;
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
      render();
    });
  });
}

async function refreshAll() {
  try {
    const [providers, boards, history, seats] = await Promise.all([
      api("/api/providers"),
      api("/api/boards"),
      api("/api/game/history"),
      api("/api/seats"),
    ]);
    state.providers = providers;
    state.boards = boards;
    state.history = history;
    if (seats && seats.board) state.seatsCfg = seats;
  } catch (err) {
    toast("无法连接后端服务，请先启动 uvicorn", true);
  }
  try {
    state.game = await api("/api/game/state");
    if (state.game) {
      state.lastSeq = state.game.public_log.length ? state.game.public_log[state.game.public_log.length - 1].seq : 0;
      state.gameId = state.game.id;
    }
  } catch {
    state.game = null;
  }
}

function bindWs() {
  const connect = () => {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/game`);
    state.ws = ws;
    ws.onopen = () => $("#wsDot").className = "ws-dot on";
    ws.onclose = () => {
      $("#wsDot").className = "ws-dot off";
      clearTimeout(state.wsRetry);
      state.wsRetry = setTimeout(connect, 2000);
    };
    ws.onerror = () => $("#wsDot").className = "ws-dot off";
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "state") {
        onState(msg.data);
      }
    };
  };
  connect();
}

function onState(game) {
  const isNewGame = state.gameId !== game.id;
  state.game = game;
  state.gameId = game.id;
  if (isNewGame || !game.public_log.length) {
    state.lastSeq = 0;
    state.winnerShown = null;
    const feed = $("#publicFeed");
    if (feed) feed.innerHTML = "";
  }
  updatePhasePill();
  if (state.view === "game") {
    renderJudgeBar(game);
    renderSeats(game);
    renderFeed(game);
    renderControls(game);
    if (state.selectedSeat) {
      const seat = game.seats.find((s) => s.seat === state.selectedSeat);
      if (seat) renderDrawer(seat);
      else state.selectedSeat = null;
    }
    if (game.status === "finished" && state.winnerShown !== game.id) {
      state.winnerShown = game.id;
      showWinner(game);
    }
  }
}

function updatePhasePill() {
  const game = state.game;
  if (!game) { $("#phasePill").textContent = "准备中"; return; }
  const sub = game.sub_phase;
  const map = {
    lobby: "准备中",
    role_deal: "分发身份",
    night_guard: "守卫守夜", night_wolf: "狼人行动", night_seer: "预言家查验",
    night_witch: "女巫行动", night_resolve: "夜晚结算",
    day_reveal: "公布死讯", day_speech: "白天发言", day_vote: "白天投票",
    day_tiebreak: "平票 PK", day_banish: "放逐结算",
    finished: "对局结束",
  };
  const key = `${game.phase}${sub ? "_" + sub : ""}`;
  $("#phasePill").textContent = map[key] || game.phase || "准备中";
}

// ---------- 渲染 ----------

function render() {
  if (state.view === "setup") renderSetup();
  else if (state.view === "game") renderGame();
  else renderHistory();
}

function renderSetup() {
  const main = $("#main");
  main.innerHTML = `
    <div class="section">
      <div class="section-title">⚙️ 对局设置</div>
      <div class="section-desc">第一步添加并测试模型（至少 2 个不同模型）；第二步把模型分配到座位，并指定法官（Leader）。</div>
    </div>
    <div class="tabs">
      <button class="tab-btn ${state.setupTab === "providers" ? "active" : ""}" data-tab="providers">🔌 模型配置</button>
      <button class="tab-btn ${state.setupTab === "seats" ? "active" : ""}" data-tab="seats">🪑 座位与法官</button>
    </div>
    <div id="setupBody"></div>
  `;
  main.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.setupTab = btn.dataset.tab;
      renderSetup();
    });
  });
  if (state.setupTab === "providers") renderProvidersTab();
  else renderSeatsTab();
}

function renderProvidersTab() {
  const body = $("#setupBody");
  const options = Object.entries(PRESETS).map(([k, v]) => `<option value="${k}">${v.label}</option>`).join("");
  body.innerHTML = `
    <div class="card section" style="padding: 18px">
      <div class="section-title" style="font-size:16px">添加模型</div>
      <div class="provider-form">
        <div>
          <label class="label">预设</label>
          <select id="pPreset" class="select">${options}</select>
        </div>
        <div>
          <label class="label">显示名称</label>
          <input id="pLabel" class="input" placeholder="例如 DeepSeek">
        </div>
        <div>
          <label class="label">API 地址（OpenAI 兼容）</label>
          <input id="pUrl" class="input" placeholder="https://api.deepseek.com/v1">
        </div>
        <div>
          <label class="label">模型名称</label>
          <input id="pModel" class="input" placeholder="deepseek-chat">
        </div>
        <div>
          <label class="label">API Key</label>
          <input id="pKey" class="input" type="password" placeholder="sk-...">
        </div>
        <div>
          <label class="label">温度</label>
          <input id="pTemp" class="input" type="number" step="0.1" min="0" max="2" value="0.8">
        </div>
      </div>
      <div class="row" style="margin-top:14px;justify-content:flex-end">
        <button class="btn btn-primary" id="pAdd">＋ 添加到列表</button>
        <button class="btn btn-success" id="pSave">💾 保存全部</button>
      </div>
    </div>
    <div class="card section" style="padding: 8px 0">
      <div class="provider-table-wrap">
        <table>
          <thead><tr><th>名称</th><th>模型</th><th>API 地址</th><th>状态</th><th style="width:110px">操作</th></tr></thead>
          <tbody id="pTable"></tbody>
        </table>
      </div>
    </div>
  `;

  const preset = $("#pPreset");
  const applyPreset = () => {
    const p = PRESETS[preset.value];
    $("#pLabel").value = p.label;
    $("#pUrl").value = p.api_url;
    $("#pModel").value = p.model;
  };
  preset.addEventListener("change", applyPreset);
  applyPreset();

  $("#pAdd").addEventListener("click", () => {
    const item = {
      id: Date.now(),
      provider: preset.value,
      label: $("#pLabel").value.trim() || preset.value,
      api_url: $("#pUrl").value.trim(),
      model: $("#pModel").value.trim(),
      api_key: $("#pKey").value.trim(),
      temperature: parseFloat($("#pTemp").value) || 0.8,
      status: "untested",
    };
    if (!item.api_url || !item.model) { toast("请填写 API 地址和模型名称", true); return; }
    state.providers.push(item);
    $("#pKey").value = "";
    renderProviderTable();
  });

  $("#pSave").addEventListener("click", async () => {
    try {
      const data = await api("/api/providers", { method: "POST", body: JSON.stringify(state.providers) });
      state.providers = data.providers;
      toast("模型配置已保存");
    } catch (err) { toast(`保存失败：${err.message}`, true); }
  });

  renderProviderTable();
}

function renderProviderTable() {
  const tbody = $("#pTable");
  if (!tbody) return;
  tbody.innerHTML = state.providers.map((p) => `
    <tr>
      <td><strong>${escapeHtml(p.label || p.provider)}</strong></td>
      <td class="mono">${escapeHtml(p.model)}</td>
      <td class="mono">${escapeHtml(p.api_url)}</td>
      <td><span class="badge ${p.status === "success" ? "badge-good" : p.status === "error" ? "badge-wolf" : ""}">${escapeHtml(p.status || "untested")}</span></td>
      <td>
        <div class="row" style="gap:6px">
          <button class="btn btn-sm" data-test="${p.id}">测试</button>
          <button class="btn btn-sm btn-danger" data-del="${p.id}">删除</button>
        </div>
      </td>
    </tr>
  `).join("");
  tbody.querySelectorAll("[data-test]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const p = state.providers.find((x) => x.id === Number(btn.dataset.test));
      if (!p) return;
      p.status = "testing";
      renderProviderTable();
      try {
        const res = await api("/api/providers/test", { method: "POST", body: JSON.stringify(p) });
        p.status = res.success ? "success" : "error";
        toast(res.success ? res.detail : res.detail, !res.success);
      } catch (err) {
        p.status = "error";
        toast(`测试失败：${err.message}`, true);
      }
      renderProviderTable();
    });
  });
  tbody.querySelectorAll("[data-del]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.providers = state.providers.filter((x) => x.id !== Number(btn.dataset.del));
      renderProviderTable();
    });
  });
}

function renderSeatsTab() {
  const body = $("#setupBody");
  const boards = Object.entries(state.boards || {});
  if (!state.seatsCfg) {
    state.seatsCfg = {
      board: boards.length ? boards[0][0] : "6",
      judge: { name: "法官", provider_id: state.providers[0]?.id ?? 0 },
      seats: [],
    };
  }
  const boardOptions = boards.map(([id, b]) => `<option value="${id}" ${state.seatsCfg.board === id ? "selected" : ""}>${b.name}（${b.desc}）</option>`).join("");
  const providerOptions = (selected) => state.providers.map((p) =>
    `<option value="${p.id}" ${selected === p.id ? "selected" : ""}>${escapeHtml(p.label || p.model)}（${escapeHtml(p.model)}）</option>`
  ).join("");

  body.innerHTML = `
    <div class="card section" style="padding:18px">
      <div class="row-between">
        <div>
          <div class="section-title" style="font-size:16px">板子与法官（Leader）</div>
          <div class="hint">法官负责主持流程、分发身份牌、公布结果并判定胜负。</div>
        </div>
        <div style="min-width:260px">
          <label class="label">选择板子</label>
          <select id="boardSel" class="select">${boardOptions}</select>
        </div>
      </div>
      <div class="judge-card" style="margin-top:16px">
        <div class="emoji">⚖️</div>
        <div class="flex-1">
          <div class="judge-name">法官（Leader Agent）</div>
          <div class="hint">法官也由 AI 模型扮演，负责所有阶段播报与最终判决。</div>
        </div>
        <div style="min-width:240px">
          <label class="label">法官模型</label>
          <select id="judgeSel" class="select">${providerOptions(state.seatsCfg.judge.provider_id)}</select>
        </div>
      </div>
    </div>

    <div class="card section" style="padding:18px">
      <div class="row-between">
        <div>
          <div class="section-title" style="font-size:16px">玩家座位（Teammates）</div>
          <div class="hint">每个座位 = 一个独立 Agent，拥有独立思考区与记忆；身份牌开局随机分发。</div>
        </div>
        <div class="row">
          <span class="hint">不同模型数：<strong id="modelCount" style="color:var(--gold)">0</strong> / 至少 2</span>
          <button class="btn btn-primary" id="saveSeats">💾 保存座位</button>
          <button class="btn btn-success" id="startSeats">🚀 保存并开局</button>
        </div>
      </div>
      <div class="seat-grid" id="seatGrid" style="margin-top:14px"></div>
    </div>
  `;

  const syncSeats = () => {
    const board = state.boards[state.seatsCfg.board];
    const count = board ? Object.values(board.roles).reduce((a, b) => a + b, 0) : 0;
    while (state.seatsCfg.seats.length < count) {
      state.seatsCfg.seats.push({ name: `${state.seatsCfg.seats.length + 1}号位`, provider_id: state.providers[0]?.id ?? 0 });
    }
    state.seatsCfg.seats = state.seatsCfg.seats.slice(0, count);
    renderSeatGrid();
  };

  const renderSeatGrid = () => {
    const grid = $("#seatGrid");
    grid.innerHTML = state.seatsCfg.seats.map((seat, i) => `
      <div class="seat-card">
        <div class="seat-head">
          <span class="seat-emoji">🪑</span>
          <input class="input seat-name" data-idx="${i}" value="${escapeHtml(seat.name)}" placeholder="${i + 1}号位">
        </div>
        <select class="select seat-provider" data-idx="${i}">
          <option value="">选择模型…</option>
          ${state.providers.map((p) => `<option value="${p.id}" ${seat.provider_id === p.id ? "selected" : ""}>${escapeHtml(p.label || p.model)}（${escapeHtml(p.model)}）</option>`).join("")}
        </select>
      </div>
    `).join("");
    grid.querySelectorAll(".seat-name").forEach((input) => {
      input.addEventListener("input", () => {
        state.seatsCfg.seats[Number(input.dataset.idx)].name = input.value.trim() || `${Number(input.dataset.idx) + 1}号位`;
      });
    });
    grid.querySelectorAll(".seat-provider").forEach((sel) => {
      sel.addEventListener("change", () => {
        state.seatsCfg.seats[Number(sel.dataset.idx)].provider_id = Number(sel.value) || 0;
        updateModelCount();
      });
    });
    updateModelCount();
  };

  const updateModelCount = () => {
    const ids = new Set([...(state.seatsCfg.seats.map((s) => s.provider_id)), state.seatsCfg.judge.provider_id].filter((x) => x > 0));
    const el = $("#modelCount");
    if (el) {
      el.textContent = ids.size;
      el.style.color = ids.size >= 2 ? "var(--green)" : "var(--gold)";
    }
  };

  $("#boardSel").addEventListener("change", () => {
    state.seatsCfg.board = $("#boardSel").value;
    state.seatsCfg.judge.provider_id = state.providers[0]?.id ?? 0;
    syncSeats();
  });
  $("#judgeSel").addEventListener("change", () => {
    state.seatsCfg.judge.provider_id = Number($("#judgeSel").value) || 0;
    updateModelCount();
  });
  $("#saveSeats").addEventListener("click", async () => saveSeatsConfig(false));
  $("#startSeats").addEventListener("click", async () => saveSeatsConfig(true));
  syncSeats();
  syncSeatConfigFromDom();
  updateModelCount();
}

function syncSeatConfigFromDom() {
  const judgeSel = $("#judgeSel");
  if (judgeSel) {
    state.seatsCfg.judge.provider_id = Number(judgeSel.value) || 0;
  }
  document.querySelectorAll(".seat-provider").forEach((sel) => {
    const idx = Number(sel.dataset.idx);
    if (state.seatsCfg.seats[idx]) {
      state.seatsCfg.seats[idx].provider_id = Number(sel.value) || 0;
    }
  });
  document.querySelectorAll(".seat-name").forEach((input) => {
    const idx = Number(input.dataset.idx);
    if (state.seatsCfg.seats[idx]) {
      state.seatsCfg.seats[idx].name = input.value.trim() || `${idx + 1}号位`;
    }
  });
}

async function saveSeatsConfig(start) {
  try {
    syncSeatConfigFromDom();
    if (state.providers.length < 2) {
      toast("请先在「模型配置」中添加并保存至少 2 个模型", true);
      return;
    }
    const missing = [];
    state.seatsCfg.seats.forEach((s, i) => {
      if (!s.provider_id) missing.push(`${i + 1}号位`);
    });
    if (!state.seatsCfg.judge.provider_id) missing.push("法官");
    if (missing.length) {
      toast(`以下位置未选择模型：${missing.join("、")}`, true);
      return;
    }
    await api("/api/providers", { method: "POST", body: JSON.stringify(state.providers) });
    await api("/api/seats", { method: "POST", body: JSON.stringify(state.seatsCfg) });
    if (start) {
      await api("/api/game/start", { method: "POST" });
      state.view = "game";
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === "game"));
      await refreshGameState();
      render();
      toast("对局开始！法官正在分发身份牌…");
    } else {
      toast("座位配置已保存");
    }
  } catch (err) {
    toast(err.message, true);
  }
}

// ---------- 对局页 ----------

function renderGame() {
  const main = $("#main");
  const game = state.game || { status: "lobby", seats: [], public_log: [], judge: null };
  main.innerHTML = `
    <div class="game-layout">
      <div class="judge-bar" id="judgeBar"></div>
      <div class="table-wrap" id="tableWrap">
        <div class="table-ring"></div>
        <div class="public-area">
          <div class="pa-head">
            <span>🗣️ 公共区 · 全流程直播</span>
            <span class="muted" id="phaseLabel"></span>
          </div>
          <div class="pa-body" id="publicFeed"></div>
        </div>
        <div id="seatLayer"></div>
      </div>
      <div class="controls card" id="controls"></div>
    </div>
  `;
  renderJudgeBar(game);
  renderSeats(game);
  renderFeed(game, true);
  renderControls(game);
  layoutSeats();
  if (!window._wolfLayoutBound) {
    window.addEventListener("resize", layoutSeats);
    window._wolfLayoutBound = true;
  }
}

function renderJudgeBar(game) {
  const bar = $("#judgeBar");
  if (!bar) return;
  const judge = game.judge || {};
  const lastJudge = [...(game.public_log || [])].reverse().find((e) => e.type === "judge");
  bar.innerHTML = `
    <div class="emoji">⚖️</div>
    <div>
      <div class="judge-name">法官（Leader）</div>
      <div class="judge-model">${escapeHtml(judge.provider_label || "")} · ${escapeHtml(judge.model || "")}</div>
    </div>
    <div class="judge-speech">${escapeHtml(lastJudge ? lastJudge.content : "等待法官宣布对局开始…")}</div>
  `;
}

function renderSeats(game) {
  const layer = $("#seatLayer");
  if (!layer) return;
  layer.innerHTML = (game.seats || []).map((s) => {
    const roleHtml = state.showRoles && s.role_name
      ? `<span class="sn-role" style="color:${s.faction === "wolf" ? "var(--red)" : "var(--green)"}">${escapeHtml(s.role_name)}</span>`
      : `<span class="sn-role">？？？</span>`;
    const potions = s.role === "witch" && s.is_alive
      ? `<div class="sn-potions">💊${s.witch.medicine ? "" : "✖️"} 🧪${s.witch.poison ? "" : "✖️"}</div>` : "";
    const status = s.is_alive
      ? (s.status === "idle" ? `<span class="sn-status alive">存活</span>`
        : `<span class="sn-status work">${STATUS_TEXT[s.status] || "行动中"}</span>`)
      : `<span class="sn-status dead">已淘汰</span>`;
    return `
      <div class="seat-node ${s.is_alive ? "" : "dead"} ${s.status !== "idle" && s.is_alive ? s.status : ""}" data-seat="${s.seat}" style="cursor:pointer">
        <span class="sn-emoji">${s.emoji || "🪑"}</span>
        <div class="sn-name">${escapeHtml(s.name)}</div>
        <div class="sn-model">${escapeHtml(s.model || "")}</div>
        ${roleHtml}
        ${status}
        ${potions}
      </div>
    `;
  }).join("");
  layer.querySelectorAll(".seat-node").forEach((node) => {
    node.addEventListener("click", () => {
      const seat = (game.seats || []).find((s) => s.seat === Number(node.dataset.seat));
      if (seat) openDrawer(seat);
    });
  });
  layoutSeats();
}

function layoutSeats() {
  const wrap = $("#tableWrap");
  const nodes = document.querySelectorAll("#seatLayer .seat-node");
  if (!wrap || !nodes.length) return;
  const w = wrap.clientWidth, h = wrap.clientHeight;
  const cx = w / 2, cy = h / 2;
  const radius = Math.min(w, h) / 2 - 96;
  const n = nodes.length;
  nodes.forEach((node, i) => {
    const angle = (-90 + (360 / n) * i) * Math.PI / 180;
    node.style.left = `${cx + radius * Math.cos(angle)}px`;
    node.style.top = `${cy + radius * Math.sin(angle)}px`;
  });
}

function renderFeed(game, reset = false) {
  const feed = $("#publicFeed");
  if (!feed) return;
  if (reset) {
    feed.innerHTML = "";
    state.lastSeq = game.public_log.length ? game.public_log[game.public_log.length - 1].seq : 0;
  }
  const entries = (game.public_log || []).filter((e) => e.seq > state.lastSeq);
  if (!entries.length) return;
  const frag = document.createDocumentFragment();
  entries.forEach((e) => {
    const div = document.createElement("div");
    div.className = `feed-item ${e.type}`;
    const name = e.seat && e.seat !== 0 ? `<span class="fi-name">${escapeHtml((game.seats || []).find((s) => s.seat === e.seat)?.name || "")}</span>` : "";
    div.innerHTML = `<span class="fi-icon">${FEED_ICON[e.type] || "•"}</span><div>${name}<span>${escapeHtml(e.content)}</span><span class="fi-time">${escapeHtml(e.time)}</span></div>`;
    frag.appendChild(div);
  });
  feed.appendChild(frag);
  state.lastSeq = entries[entries.length - 1].seq;
  feed.scrollTop = feed.scrollHeight;
}

function renderControls(game) {
  const box = $("#controls");
  if (!box) return;
  const running = game.status === "running";
  const paused = game.paused;
  box.innerHTML = `
    <div class="group">
      ${game.status === "lobby" ? `<button class="btn btn-success" id="btnStart">🚀 开始对局</button>` : ""}
      ${running && !paused ? `<button class="btn btn-warning" id="btnPause" style="border-color:rgba(245,196,81,.4);color:var(--gold)">⏸️ 暂停</button>` : ""}
      ${running && paused ? `<button class="btn btn-success" id="btnResume">▶️ 继续</button>` : ""}
      ${game.status === "finished" ? `<button class="btn btn-primary" id="btnAgain">🔄 再来一局</button>` : ""}
      <button class="btn btn-ghost" id="btnReset">🗑️ 重置</button>
    </div>
    <div class="group">
      <label class="switch"><input type="checkbox" id="showRoles" ${state.showRoles ? "checked" : ""}> 显示身份</label>
      <label class="switch">速度 <input type="range" id="speedRange" min="0.5" max="5" step="0.5" value="${state.speed}"> <span id="speedVal">${state.speed}x</span></label>
    </div>
  `;
  const btnStart = $("#btnStart");
  if (btnStart) btnStart.addEventListener("click", async () => {
    try {
      await api("/api/game/start", { method: "POST" });
      await refreshGameState();
    } catch (err) { toast(err.message, true); }
  });
  const btnPause = $("#btnPause");
  if (btnPause) btnPause.addEventListener("click", () => api("/api/game/pause", { method: "POST" }).catch((e) => toast(e.message, true)));
  const btnResume = $("#btnResume");
  if (btnResume) btnResume.addEventListener("click", () => api("/api/game/resume", { method: "POST" }).catch((e) => toast(e.message, true)));
  const btnAgain = $("#btnAgain");
  if (btnAgain) btnAgain.addEventListener("click", async () => {
    await api("/api/game/reset", { method: "POST" });
    state.view = "setup";
    render();
  });
  const btnReset = $("#btnReset");
  if (btnReset) btnReset.addEventListener("click", async () => {
    await api("/api/game/reset", { method: "POST" });
    state.lastSeq = 0;
    renderGame();
  });
  const showRoles = $("#showRoles");
  if (showRoles) showRoles.addEventListener("change", () => {
    state.showRoles = showRoles.checked;
    renderSeats(state.game || { seats: [] });
    if (state.selectedSeat) renderDrawer(state.game.seats.find((s) => s.seat === state.selectedSeat));
  });
  const speedRange = $("#speedRange");
  if (speedRange) speedRange.addEventListener("input", () => {
    state.speed = parseFloat(speedRange.value);
    $("#speedVal").textContent = `${state.speed}x`;
  });
  if (speedRange) speedRange.addEventListener("change", () => {
    api("/api/game/speed", { method: "POST", body: JSON.stringify({ speed: state.speed }) }).catch(() => {});
  });
}

async function refreshGameState() {
  try {
    state.game = await api("/api/game/state");
    onState(state.game);
  } catch { /* 对局尚未开始 */ }
}

// ---------- 独立思考抽屉 ----------

function openDrawer(seat) {
  state.selectedSeat = seat.seat;
  state.drawerTab = "secret";
  renderDrawer(seat);
  const drawer = $("#drawer");
  drawer.classList.remove("hidden");
  requestAnimationFrame(() => drawer.classList.add("open"));
}

function closeDrawer() {
  const drawer = $("#drawer");
  drawer.classList.remove("open");
  setTimeout(() => drawer.classList.add("hidden"), 240);
  state.selectedSeat = null;
}

function renderDrawer(seat) {
  const drawer = $("#drawer");
  if (!drawer) return;
  const roleText = seat.role_name ? `${seat.role_name}（${seat.faction === "wolf" ? "狼人阵营" : "好人阵营"}）` : "尚未分发";
  const secrets = seat.secrets || "暂无";
  const memory = seat.memory || "（暂无记忆摘要）";
  const thinking = (seat.thinking || []).slice().reverse();

  drawer.innerHTML = `
    <div class="drawer-head">
      <span class="emoji">${seat.emoji || "🪑"}</span>
      <div class="title">
        <h2>${escapeHtml(seat.name)} <span class="badge ${seat.is_alive ? "badge-good" : "badge-wolf"}">${seat.is_alive ? "存活" : "已淘汰"}</span></h2>
        <p>${escapeHtml(seat.model || "")} · 独立 Agent 思考区</p>
      </div>
      <button class="drawer-close" id="drawerClose">✕</button>
    </div>
    <div class="drawer-tabs">
      <button data-tab="secret" class="${state.drawerTab === "secret" ? "active" : ""}">🔒 身份与私密</button>
      <button data-tab="memory" class="${state.drawerTab === "memory" ? "active" : ""}">🧠 记忆</button>
      <button data-tab="think" class="${state.drawerTab === "think" ? "active" : ""}">💭 思考记录 (${thinking.length})</button>
    </div>
    <div class="drawer-body" id="drawerBody"></div>
  `;
  $("#drawerClose").addEventListener("click", closeDrawer);
  drawer.querySelectorAll(".drawer-tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.drawerTab = btn.dataset.tab;
      renderDrawer(seat);
    });
  });

  const body = $("#drawerBody");
  if (state.drawerTab === "secret") {
    body.innerHTML = `
      <div class="info-line"><span class="k">身份牌</span><span>${escapeHtml(roleText)}</span></div>
      <div class="info-line"><span class="k">阵营</span><span style="color:${seat.faction === "wolf" ? "var(--red)" : "var(--green)"}">${seat.faction === "wolf" ? "🐺 狼人阵营" : "🕊️ 好人阵营"}</span></div>
      <div class="info-line"><span class="k">私密信息</span><span class="memory-box" style="white-space:pre-wrap;width:100%">${escapeHtml(secrets)}</span></div>
      ${seat.role === "witch" ? `<div class="info-line"><span class="k">药水</span><span>💊 解药 ${seat.witch.medicine ? "可用" : "已用"} · 🧪 毒药 ${seat.witch.poison ? "可用" : "已用"}</span></div>` : ""}
      ${seat.role === "seer" && seat.seer_checks.length ? `<div class="info-line"><span class="k">查验记录</span><span>${seat.seer_checks.map((c) => `${c.day}晚 ${escapeHtml(c.target)}：${c.is_wolf ? "🐺 狼人" : "✅ 好人"}`).join("<br>")}</span></div>` : ""}
      ${seat.role === "guard" && seat.guard_last ? `<div class="info-line"><span class="k">上一晚守护</span><span>${escapeHtml(seat.guard_last)}</span></div>` : ""}
    `;
  } else if (state.drawerTab === "memory") {
    body.innerHTML = `<div class="memory-box">${escapeHtml(memory)}</div>`;
  } else {
    body.innerHTML = thinking.length ? thinking.map((t, i) => `
      <details class="think-item">
        <summary><span class="ti-kind">${escapeHtml(t.kind)}</span> ${escapeHtml(t.time)}<span style="margin-left:auto">▾</span></summary>
        <div class="ti-body">
          <div class="tb-label">模型输入（提示词）</div>
          <pre>${escapeHtml(t.prompt)}</pre>
          ${t.reasoning ? `<div class="tb-label">💭 内心推理</div><pre class="reasoning">${escapeHtml(t.reasoning)}</pre>` : ""}
          <div class="tb-label">模型输出</div>
          <pre class="${t.response.startsWith("思考") || t.response.includes("行动：") ? "action" : ""}">${escapeHtml(t.response)}</pre>
        </div>
      </details>
    `).join("") : `<div class="hint">该玩家还没有思考记录。</div>`;
  }
}

// ---------- 胜负弹窗 ----------

function showWinner(game) {
  const winnerEmoji = game.winner === "wolf" ? "🐺" : "🕊️";
  const players = (game.seats || []).map((s) => `
    <span class="badge ${s.faction === "wolf" ? "badge-wolf" : "badge-good"}">${escapeHtml(s.name)} · ${escapeHtml(s.role_name || "?")} ${s.is_alive ? "存活" : "淘汰"}</span>
  `).join("");
  const overlay = $("#overlay");
  overlay.innerHTML = `
    <div class="modal">
      <div class="winner-big">${winnerEmoji}</div>
      <h2>${escapeHtml(game.winner_name || "")}获胜！</h2>
      <p class="muted" style="text-align:center">共进行 ${game.day || 1} 天 · ${game.public_log.length} 条事件 · 可在历史记录中查看完整复盘</p>
      <div class="row" style="justify-content:center;gap:8px;margin-top:14px;flex-wrap:wrap">${players}</div>
      <div class="modal-actions">
        <button class="btn" id="winHistory">📜 查看历史</button>
        <button class="btn btn-primary" id="winAgain">🔄 再来一局</button>
        <button class="btn btn-ghost" id="winClose">关闭</button>
      </div>
    </div>
  `;
  overlay.classList.remove("hidden");
  $("#winClose").addEventListener("click", () => overlay.classList.add("hidden"));
  $("#winHistory").addEventListener("click", async () => {
    overlay.classList.add("hidden");
    state.history = await api("/api/game/history");
    state.view = "history";
    render();
  });
  $("#winAgain").addEventListener("click", async () => {
    overlay.classList.add("hidden");
    await api("/api/game/reset", { method: "POST" });
    state.view = "setup";
    render();
  });
}

// ---------- 历史页 ----------

function renderHistory() {
  const main = $("#main");
  const list = state.history || [];
  main.innerHTML = `
    <div class="section">
      <div class="row-between">
        <div>
          <div class="section-title">📜 对局历史</div>
          <div class="section-desc">查看过往对局、胜负与完整复盘。</div>
        </div>
        <button class="btn btn-danger btn-sm" id="clearHistory">清空历史</button>
      </div>
    </div>
    <div class="grid" id="historyList">
      ${list.length ? "" : `<div class="card" style="padding:30px;text-align:center"><div class="muted">暂无历史对局</div></div>`}
    </div>
  `;
  $("#clearHistory").addEventListener("click", async () => {
    await api("/api/game/history", { method: "DELETE" });
    state.history = [];
    renderHistory();
  });
  const listBox = $("#historyList");
  list.forEach((g) => {
    const card = document.createElement("div");
    card.className = "card history-card";
    card.innerHTML = `
      <div class="hc-head">
        <div>
          <strong style="font-size:15px">${escapeHtml(g.board || "")}</strong>
          <span class="badge ${g.winner === "wolf" ? "badge-wolf" : "badge-good"}" style="margin-left:8px">${g.winner === "wolf" ? "🐺 狼人胜" : "🕊️ 好人胜"}</span>
        </div>
        <div class="row">
          <button class="btn btn-sm btn-primary" data-view="${g.id}">查看详情</button>
          <button class="btn btn-sm btn-danger" data-del="${g.id}">删除</button>
        </div>
      </div>
      <div class="hc-meta">${escapeHtml(g.date)} · ${g.rounds} 天 · ${g.messages} 条事件</div>
      <div class="hc-players">${(g.players || []).map((p) => `<span class="badge ${p.faction === "wolf" ? "badge-wolf" : "badge-good"}">${escapeHtml(p.name)} · ${escapeHtml(p.role_name || p.role || "?")} ${p.is_alive ? "存活" : "淘汰"}</span>`).join("")}</div>
    `;
    card.querySelector("[data-view]").addEventListener("click", () => showHistoryDetail(g));
    card.querySelector("[data-del]").addEventListener("click", async () => {
      await api(`/api/game/history/${g.id}`, { method: "DELETE" });
      state.history = await api("/api/game/history");
      renderHistory();
    });
    listBox.appendChild(card);
  });
}

function showHistoryDetail(g) {
  const overlay = $("#overlay");
  overlay.innerHTML = `
    <div class="modal">
      <h2>${escapeHtml(g.board || "对局")} · ${g.winner === "wolf" ? "🐺 狼人胜" : "🕊️ 好人胜"}</h2>
      <p class="muted" style="text-align:center">${escapeHtml(g.date)} · ${g.rounds} 天 · ${g.messages} 条事件</p>
      <div class="row" style="gap:6px;margin:14px 0;flex-wrap:wrap">
        ${(g.players || []).map((p) => `<span class="badge ${p.faction === "wolf" ? "badge-wolf" : "badge-good"}">${escapeHtml(p.name)} · ${escapeHtml(p.role_name || p.role)} · ${escapeHtml(p.model)}</span>`).join("")}
      </div>
      <div class="memory-box" style="max-height:420px;overflow-y:auto">${(g.log || []).map((line) => escapeHtml(line)).join("<br>")}</div>
      <div class="modal-actions"><button class="btn" id="histClose">关闭</button></div>
    </div>
  `;
  overlay.classList.remove("hidden");
  $("#histClose").addEventListener("click", () => overlay.classList.add("hidden"));
  overlay.addEventListener("click", (e) => { if (e.target === overlay) overlay.classList.add("hidden"); });
}

document.addEventListener("DOMContentLoaded", init);
