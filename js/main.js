function werewolfGame() {
    return {
        // 页面状态
        currentPage: 'config',
        configTab: 'providers', // 'providers' or 'roles'

        // AI模型供应商配置
        llmProviders: [],
        newProvider: {
            provider: 'deepseek',
            modelName: 'deepseek-chat',
            apiUrl: 'https://api.deepseek.com/chat/completions',
            apiKey: ''
        },
        providerDefaults: {
            'deepseek': { apiUrl: 'https://api.deepseek.com/chat/completions', modelName: 'deepseek-chat' },
            'doubao': { apiUrl: 'https://ark.cn-beijing.volces.com/api/v3/chat/completions', modelName: 'Doubao-pro-4k' },
            'kimi': { apiUrl: 'https://api.moonshot.cn/v1/chat/completions', modelName: 'moonshot-v1-8k' },
            'qwen': { apiUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions', modelName: 'qwen-plus' },
            'minmax': { apiUrl: 'https://api.minimax.chat/v1/text/chatcompletion_v2', modelName: 'abab6.5-chat' },
            'wenxin': { apiUrl: 'https://aip.baidubce.com/rpc/2.0/ai_custom/v1/wenxinworkshop/chat/completions', modelName: 'ERNIE-3.5-8K' },
        },

        // 游戏状态
        gameStarted: false,
        isProcessingPhase: false,
        gamePhase: '白天讨论',
        currentRound: 1,
        currentTime: '00:00',
        alivePlayers: 6,
        gameSpeed: 3,
        roundInfo: '第1天 - 自由讨论阶段',
        soundEnabled: true,

        // 玩家数据
        players: [
            { name: '艾米丽', role: 'werewolf', alive: true, speaking: false, avatar: 'https://i.pinimg.com/736x/f3/a4/b5/f3a4b5056518a1b81a0f0e2d4917112e.jpg', assignedModel: '', memory_summary: '', showMemory: false },
            { name: '杰克', role: 'werewolf', alive: true, speaking: false, avatar: 'https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=100&h=100&fit=crop&crop=face', assignedModel: '', memory_summary: '', showMemory: false },
            { name: '索菲亚', role: 'seer', alive: true, speaking: true, avatar: 'https://images.unsplash.com/photo-1472099645785-5658abf4ff4e?w=100&h=100&fit=crop&crop=face', assignedModel: '', memory_summary: '', showMemory: false },
            { name: '莉莉', role: 'witch', alive: true, speaking: false, avatar: 'https://i.pinimg.com/736x/7a/1a/8b/7a1a8b6721644513374d3b943d27a74a.jpg', assignedModel: '', memory_summary: '', showMemory: false },
            { name: '汤姆', role: 'villager', alive: true, speaking: false, avatar: 'https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=100&h=100&fit=crop&crop=face', assignedModel: '', memory_summary: '', showMemory: false },
            { name: '安娜', role: 'villager', alive: false, speaking: false, avatar: 'https://images.unsplash.com/photo-1438761681033-6461ffad8d80?w=100&h=100&fit=crop&crop=face', assignedModel: '', memory_summary: '', showMemory: false }
        ],

        // 游戏数据
        chatLog: [],
        recentEvents: [],
        gameHistory: [],

        // 计算属性
        get successfulProviders() {
            return this.llmProviders.filter(p => p.status === 'success');
        },

        gameSocket: null,

        // 方法
        async init() {
            this.$watch('newProvider.provider', (newVal) => {
                const defaults = this.providerDefaults[newVal];
                if (defaults) {
                    this.newProvider.apiUrl = defaults.apiUrl;
                    this.newProvider.modelName = defaults.modelName;
                }
            });

            await this.loadProviders();
            await this.loadRoleAssignments();
            await this.loadLlmAssignments();
            await this.loadGameHistory();

            this.updateTime();
            setInterval(() => this.updateTime(), 1000);
            this.createParticles();
        },

        async loadProviders() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/providers');
                if (!response.ok) {
                    throw new Error(`HTTP error! status: ${response.status}`);
                }
                const data = await response.json();
                this.llmProviders = data.map(p => ({ ...p, status: p.status || 'untested' }));
            } catch (error) {
                console.error('Failed to load providers:', error);
                alert('无法加载模型供应商配置，请检查后端服务是否运行。将使用空列表。');
                this.llmProviders = [];
            }
        },

        async loadRoleAssignments() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/roles/assignments');
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const assignments = await response.json();
                if (Object.keys(assignments).length > 0) {
                    this.players.forEach(player => {
                        if (assignments[player.name]) {
                            player.role = assignments[player.name];
                        }
                    });
                }
            } catch (error) {
                console.error('Failed to load role assignments:', error);
            }
        },

        async loadLlmAssignments() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/llm/assignments');
                if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`);
                const assignments = await response.json();
                if (Object.keys(assignments).length > 0) {
                    this.players.forEach(player => {
                        if (assignments[player.name]) {
                            player.assignedModel = assignments[player.name];
                        }
                    });
                }
            } catch (error) {
                console.error('Failed to load LLM assignments:', error);
            }
        },

        async saveProviders() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/providers', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.llmProviders),
                });
                if (!response.ok) {
                    const errorData = await response.json();
                    throw new Error(errorData.detail || 'Failed to save providers');
                }
                alert('模型供应商配置已保存！');
            } catch (error) {
                console.error('Error saving providers:', error);
                alert(`保存失败: ${error.message}`);
            }
        },

        addProvider() {
            if (!this.newProvider.apiKey || !this.newProvider.apiUrl || !this.newProvider.modelName) {
                alert('请填写所有必填字段！');
                return;
            }
            this.llmProviders.push({
                id: Date.now(),
                ...this.newProvider,
                status: 'untested'
            });
            this.newProvider.apiKey = '';
        },

        deleteProvider(id) {
            this.llmProviders = this.llmProviders.filter(p => p.id !== id);
        },

        async testProvider(id) {
            const provider = this.llmProviders.find(p => p.id === id);
            if (!provider) return;

            provider.status = 'testing';

            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/providers/test', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(provider),
                });

                const result = await response.json();

                if (response.ok && result.success) {
                    provider.status = 'success';
                } else {
                    provider.status = 'error';
                    alert(`测试失败: ${result.detail || '未知错误'}`);
                }
            } catch (error) {
                provider.status = 'error';
                console.error('Error testing provider:', error);
                alert(`测试连接时发生错误: ${error.message}`);
            }
        },

        setupWebSocket() {
            const socketUrl = 'ws://127.0.0.1:8000/ws/game';
            if (this.gameSocket && this.gameSocket.readyState === WebSocket.OPEN) {
                console.log("WebSocket is already connected.");
                return;
            }
            this.gameSocket = new WebSocket(socketUrl);

            this.gameSocket.onopen = (event) => {
                console.log("WebSocket connection established.");
                this.addEvent('system', '成功连接到游戏服务器。');
                // If we are reconnecting to an ongoing game, fetch the latest state
                if (this.currentPage === 'game') {
                    this.fetchGameState();
                }
            };

            this.gameSocket.onmessage = (event) => {
                const message = JSON.parse(event.data);
                switch (message.type) {
                    case 'state_update':
                        this.updateGameState(message.data);
                        break;
                    case 'player_speaking':
                        this.handlePlayerSpeaking(message.data);
                        break;
                    case 'player_spoke':
                        this.handlePlayerSpoke(message.data);
                        break;
                    case 'key_event':
                        this.addEvent(message.data.type, message.data.message);
                        break;
                    case 'game_over':
                        this.handleGameOver(message.data);
                        break;
                }
            };

            this.gameSocket.onclose = (event) => {
                console.log("WebSocket connection closed. Attempting to reconnect in 3 seconds...");
                this.addEvent('system', '与游戏服务器的连接已断开，正在尝试重新连接...');
                setTimeout(() => {
                    this.setupWebSocket(); // Reconnect
                }, 3000);
            };

            this.gameSocket.onerror = (error) => {
                console.error("WebSocket error:", error);
                this.addEvent('system', '连接出现错误，请检查网络和服务器状态。');
                // The onclose event will usually fire after an error, triggering the reconnect logic.
            };
        },

        async fetchGameState() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/game/state');
                if (response.ok) {
                    const state = await response.json();
                    this.updateGameState(state);
                    console.log("Successfully fetched and restored game state after reconnecting.");
                } else {
                    console.error('Failed to fetch game state after reconnecting.');
                    this.currentPage = 'config'; // If we can't get state, go back to config
                    this.gameStarted = false;
                }
            } catch (error) {
                console.error('Error fetching game state:', error);
                this.currentPage = 'config';
                this.gameStarted = false;
            }
        },

        async startGame() {
            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/game/start', { method: 'POST' });
                if (!response.ok) {
                    const errorData = await response.json();
                    throw new Error(errorData.detail || 'Failed to start game');
                }
                const data = await response.json();
                this.currentPage = 'game';
                this.gameStarted = true;
                this.updateGameState(data.game_state);
                this.addEvent('phase', '游戏正式开始');
                this.playSound('day_start');

                this.setupWebSocket();

            } catch (error) {
                console.error('Error starting game:', error);
                alert(`游戏启动失败: ${error.message}`);
            }
        },

        async nextPhase() {
            if (!this.gameStarted || this.isProcessingPhase) return;
            this.isProcessingPhase = true;

            try {
                const response = await fetch('http://127.0.0.1:8000/api/v1/game/next_phase', { method: 'POST' });
                if (response.ok) {
                    const state = await response.json();
                    this.updateGameState(state);

                    if (state.status === 'finished') {
                        this.gameStarted = false;
                        clearInterval(this.gameLoopInterval);
                        this.addEvent('phase', `游戏结束! ${state.winner} 胜利!`)
                        this.playSound('victory');
                    }
                } else {
                    const errorData = await response.json();
                    console.error('Failed to advance phase:', errorData.detail);
                    // Stop the loop on critical error
                    clearInterval(this.gameLoopInterval);
                }
            } catch (error) {
                console.error('Error in game loop:', error);
                clearInterval(this.gameLoopInterval);
            }

            this.isProcessingPhase = false;
        },

        handleGameOver(state) {
            this.gameStarted = false;
            this.updateGameState(state);
            this.addEvent('phase', `游戏结束! ${state.winner} 胜利!`)
            this.playSound('victory');
            this.loadGameHistory(); // Refresh history
        },

        handlePlayerSpeaking(data) {
            const player = this.players.find(p => p.name === data.name);
            if (player) {
                this.players.forEach(p => p.speaking = false);
                player.speaking = true;
            }
        },

        handlePlayerSpoke(data) {
            const player = this.players.find(p => p.name === data.name);
            if (player) {
                player.speaking = false;
                this.typewriter(player, data.content);
            }
        },

        typewriter(player, text) {
            let i = 0;
            const speed = 50; // milliseconds per character
            const message = {
                type: 'ai',
                name: player.name,
                time: new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
                content: '',
                avatar: player.avatar
            };
            this.chatLog.push(message);

            const typing = () => {
                if (i < text.length) {
                    message.content += text.charAt(i);
                    i++;
                    this.$nextTick(() => {
                        const chatLogEl = document.getElementById('chatLog');
                        if (chatLogEl) chatLogEl.scrollTop = chatLogEl.scrollHeight;
                    });
                    setTimeout(typing, speed);
                }
            }
            typing();
        },

        updateGameState(state) {
            // Update players
            state.players.forEach(playerState => {
                const player = this.players.find(p => p.name === playerState.id);
                if (player) {
                    player.alive = playerState.is_alive;
                    player.role = playerState.role;
                    player.memory_summary = playerState.memory_summary;
                }
            });

            // Update game info
            this.gamePhase = state.current_phase;
            this.currentRound = state.day_number;
            this.alivePlayers = state.players.filter(p => p.is_alive).length;
            this.roundInfo = `第${state.day_number}天 - ${state.current_phase}`;

            // Update chat log incrementally
            if (state.game_log.length > this.chatLog.length) {
                const newLogEntries = state.game_log.slice(this.chatLog.length);
                newLogEntries.forEach(entry => {
                    const parts = entry.split(':');
                    const name = parts.length > 1 ? parts[0].trim() : 'system';
                    const content = parts.length > 1 ? parts.slice(1).join(':').trim() : entry;
                    this.addChatMessage(name === 'system' ? 'system' : 'ai', name, content);
                });
            }

            if (state.status === 'finished') {
                this.gameStarted = false;
                clearInterval(this.gameLoopInterval);
                this.addEvent('phase', `游戏结束! ${state.winner} 胜利!`)
                this.playSound('victory');
            }
        },

        pauseGame() {
            this.gameStarted = false;
            this.addEvent('phase', '游戏已暂停');
        },

        resetGame() {
            this.gameStarted = false;
            this.currentRound = 1;
            this.alivePlayers = 6;
            this.chatLog = [];
            this.recentEvents = [];
            this.players.forEach(p => {
                p.alive = true;
                p.speaking = false;
            });
            this.addEvent('phase', '游戏已重置');
        },

        addChatMessage(type, name, content) {
            const player = this.players.find(p => p.name === name);
            this.chatLog.push({
                type,
                name,
                time: new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
                content,
                avatar: player ? player.avatar : ''
            });
            // Scroll to bottom
            setTimeout(() => {
                const chatLog = document.getElementById('chatLog');
                if (chatLog) chatLog.scrollTop = chatLog.scrollHeight;
            }, 100);
        },

        addEvent(type, message) {
            this.recentEvents.unshift({ type, message });
            if (this.recentEvents.length > 5) {
                this.recentEvents.pop();
            }
        },

        simulateEnhancedGameplay() {
            if (!this.gameStarted) return;
            const alivePlayersWithAI = this.players.filter(p => p.alive && p.assignedModel);
            if (alivePlayersWithAI.length > 0) {
                const speaker = alivePlayersWithAI[Math.floor(Math.random() * alivePlayersWithAI.length)];
                const model = this.llmProviders.find(p => p.id === parseInt(speaker.assignedModel));
                if (model) {
                    console.log(`${speaker.name} is thinking with ${model.provider} - ${model.modelName}...`);
                    this.players.forEach(p => p.speaking = false);
                    speaker.speaking = true;
                    setTimeout(() => {
                        const messages = [
                            '我强烈怀疑狼人是谁。',
                            '我们来仔细分析一下之前的发言。',
                            '我认为我们应该投票给最可疑的人。',
                            '我的分析表明我们应该警惕...'
                        ];
                        this.addChatMessage('ai', speaker.name, messages[Math.floor(Math.random() * messages.length)]);
                        speaker.speaking = false;
                    }, 1500);
                }
            }
            setTimeout(() => this.simulateEnhancedGameplay(), 3000 + Math.random() * 2000);
        },

        viewGameDetails(game) {
            // 创建模态框显示游戏详情
            const modal = document.createElement('div');
            modal.className = 'fixed inset-0 bg-black/80 flex items-center justify-center z-50';
            modal.innerHTML = `
                <div class="bg-slate-800 rounded-lg p-6 max-w-4xl max-h-[80vh] overflow-y-auto">
                    <div class="flex justify-between items-center mb-4">
                        <h2 class="text-2xl font-bold text-yellow-400">游戏详情</h2>
                        <button @click="modal.remove()" class="btn btn-ghost btn-sm">
                            <i class="fas fa-times"></i>
                        </button>
                    </div>
                    
                    <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
                        <div>
                            <h3 class="font-bold text-gray-300 mb-2">游戏信息</h3>
                            <p>ID: ${game.id}</p>
                            <p>日期: ${game.date}</p>
                            <p>持续时间: ${game.duration} 分钟</p>
                            <p>回合数: ${game.rounds}</p>
                            <p>获胜方: ${game.winner === 'werewolves' ? '狼人' : game.winner === 'villagers' ? '村民' : '未知'}</p>
                        </div>
                        <div>
                            <h3 class="font-bold text-gray-300 mb-2">玩家阵容</h3>
                            <div class="space-y-1">
                                ${game.players.map(p => `
                                    <span class="badge ${p.role === 'werewolf' ? 'badge-error' : p.role === 'seer' ? 'badge-info' : p.role === 'witch' ? 'badge-warning' : 'badge-success'}">
                                        ${p.name} - ${p.role} ${p.is_alive ? '(存活)' : '(淘汰)'}
                                    </span>
                                `).join('')}
                            </div>
                        </div>
                    </div>
                    
                    <div>
                        <h3 class="font-bold text-gray-300 mb-2">游戏日志</h3>
                        <div class="bg-slate-700 p-4 rounded max-h-96 overflow-y-auto">
                            ${game.game_log.map(log => `<div class="text-sm mb-1">${log}</div>`).join('')}
                        </div>
                    </div>
                </div>
            `;
            document.body.appendChild(modal);
            
            // 添加关闭功能
            modal.addEventListener('click', (e) => {
                if (e.target === modal) modal.remove();
            });
            
            // 添加ESC关闭
            const escListener = (e) => {
                if (e.key === 'Escape') {
                    modal.remove();
                    document.removeEventListener('keydown', escListener);
                }
            };
            document.addEventListener('keydown', escListener);
        },

        generateDemoData() {
            // 仅在加载失败时使用演示数据
            if (this.gameHistory.length > 0) return;
            for (let i = 1; i <= 3; i++) {
                this.gameHistory.push({
                    id: `demo_${i}`,
                    date: new Date(Date.now() - i * 24 * 60 * 60 * 1000).toISOString().split('T')[0],
                    winner: Math.random() > 0.5 ? 'villagers' : 'werewolves',
                    duration: Math.floor(Math.random() * 30) + 15,
                    rounds: Math.floor(Math.random() * 5) + 2,
                    messages: Math.floor(Math.random() * 60) + 20,
                    eliminations: Math.floor(Math.random() * 4) + 2,
                    players: [
                        {name: '艾米丽', role: 'werewolf', is_alive: Math.random() > 0.5},
                        {name: '杰克', role: 'werewolf', is_alive: Math.random() > 0.5},
                        {name: '索菲亚', role: 'seer', is_alive: Math.random() > 0.5},
                        {name: '莉莉', role: 'witch', is_alive: Math.random() > 0.5},
                        {name: '汤姆', role: 'villager', is_alive: Math.random() > 0.5},
                        {name: '安娜', role: 'villager', is_alive: Math.random() > 0.5}
                    ],
                    game_log: ['游戏开始！', '第1天 - 黑夜降临。', '狼人经过讨论，最终决定攻击 索菲亚。'],
                    start_time: new Date().toISOString(),
                    end_time: new Date().toISOString()
                });
            }
        },

        createParticles() {
            const container = document.getElementById('particleContainer');
            if (!container) return;
            for (let i = 0; i < 50; i++) {
                this.createParticle(container);
            }
            setInterval(() => {
                if (container.children.length < 100) {
                    this.createParticle(container);
                }
            }, 200);
        },

        createParticle(container) {
            const particle = document.createElement('div');
            particle.className = 'particle';
            particle.style.left = Math.random() * 100 + '%';
            particle.style.animationDelay = Math.random() * 10 + 's';
            particle.style.animationDuration = (8 + Math.random() * 4) + 's';
            container.appendChild(particle);
            particle.addEventListener('animationend', () => {
                particle.remove();
            });
        },

        playSound(soundType) {
            if (!this.soundEnabled) return;
            const soundMap = {
                'werewolf_kill': 'https://www.soundjay.com/misc/sounds/bell.wav',
                'witch_poison': 'https://www.soundjay.com/misc/sounds/beep.wav',
                'witch_heal': 'https://www.soundjay.com/misc/sounds/ding.wav',
                'day_start': 'https://www.soundjay.com/misc/sounds/chime.wav',
                'night_start': 'https://www.soundjay.com/misc/sounds/wind.wav',
                'vote': 'https://www.soundjay.com/misc/sounds/click.wav',
                'eliminate': 'https://www.soundjay.com/misc/sounds/explosion.wav',
                'victory': 'https://www.soundjay.com/misc/sounds/victory.wav'
            };
            try {
                const audio = new Audio(soundMap[soundType] || soundMap['click']);
                audio.volume = 0.3;
                audio.play().catch(error => {
                    console.log('音效播放失败:', error);
                    this.createSyntheticSound(soundType);
                });
            } catch (error) {
                console.log('音效系统错误:', error);
                this.createSyntheticSound(soundType);
            }
        },

        createSyntheticSound(soundType) {
            try {
                const audioContext = new (window.AudioContext || window.webkitAudioContext)();
                const oscillator = audioContext.createOscillator();
                const gainNode = audioContext.createGain();
                oscillator.connect(gainNode);
                gainNode.connect(audioContext.destination);
                const soundParams = {
                    'werewolf_kill': { frequency: 150, type: 'sawtooth', duration: 0.8 },
                    'witch_poison': { frequency: 300, type: 'square', duration: 0.3 },
                    'witch_heal': { frequency: 600, type: 'sine', duration: 0.5 },
                    'day_start': { frequency: 440, type: 'sine', duration: 1.0 },
                    'night_start': { frequency: 220, type: 'triangle', duration: 1.2 },
                    'vote': { frequency: 800, type: 'sine', duration: 0.1 },
                    'eliminate': { frequency: 100, type: 'sawtooth', duration: 1.5 },
                    'victory': { frequency: 500, type: 'sine', duration: 2.0 }
                };
                const params = soundParams[soundType] || soundParams['vote'];
                oscillator.type = params.type;
                oscillator.frequency.value = params.frequency;
                gainNode.gain.setValueAtTime(0.1, audioContext.currentTime);
                gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + params.duration);
                oscillator.start(audioContext.currentTime);
                oscillator.stop(audioContext.currentTime + params.duration);
            } catch (error) {
                console.log('合成音效创建失败:', error);
            }
        },

        toggleSound() {
            this.soundEnabled = !this.soundEnabled;
            this.playSound('vote');
        },

        switchPhase(newPhase) {
            const oldPhase = this.gamePhase;
            this.gamePhase = newPhase;
            if (newPhase.includes('白天')) {
                this.playSound('day_start');
                this.roundInfo = `第${this.currentRound}天 - 讨论投票阶段`;
            } else if (newPhase.includes('黑夜')) {
                this.playSound('night_start');
                this.roundInfo = `第${this.currentRound}夜 - 特殊角色行动`;
            }
            this.animatePhaseTransition(oldPhase, newPhase);
        },

        animatePhaseTransition(oldPhase, newPhase) {
            const transitionElement = document.createElement('div');
            transitionElement.className = 'phase-transition';
            transitionElement.innerHTML = `
                <div class="phase-transition-content">
                    <h2 class="phase-old">${oldPhase}</h2>
                    <div class="phase-arrow">→</div>
                    <h2 class="phase-new">${newPhase}</h2>
                </div>
            `;
            transitionElement.style.cssText = `
                position: fixed; top: 0; left: 0; width: 100%; height: 100%;
                background: rgba(15, 23, 42, 0.95); display: flex;
                align-items: center; justify-content: center; z-index: 9999;
                animation: phaseTransitionFade 2s ease-in-out;
            `;
            document.body.appendChild(transitionElement);
            setTimeout(() => {
                transitionElement.remove();
            }, 2000);
        },

        animatePlayerAction(playerName, actionType) {
            const player = this.players.find(p => p.name === playerName);
            if (!player) return;
            this.playSound(actionType);
            this.addEvent('action', `${playerName} ${this.getActionDescription(actionType)}`);
            this.createActionEffect(playerName, actionType);
        },

        getActionDescription(actionType) {
            const descriptions = {
                'werewolf_kill': '发动了致命攻击', 'witch_poison': '使用了毒药',
                'witch_heal': '使用了解药', 'seer_check': '进行了占卜',
                'vote': '投出了一票', 'eliminate': '被投票淘汰'
            };
            return descriptions[actionType] || '进行了神秘行动';
        },

        createActionEffect(playerName, actionType) {
            const effectElement = document.createElement('div');
            effectElement.className = 'action-effect';
            effectElement.innerHTML = this.getActionIcon(actionType);
            effectElement.style.cssText = `
                position: fixed; top: 50%; left: 50%;
                transform: translate(-50%, -50%); font-size: 3rem;
                color: ${this.getActionColor(actionType)};
                text-shadow: 0 0 20px currentColor; z-index: 1000;
                animation: actionEffect 1.5s ease-out forwards; pointer-events: none;
            `;
            document.body.appendChild(effectElement);
            setTimeout(() => {
                effectElement.remove();
            }, 1500);
        },

        getActionIcon(actionType) {
            const icons = {
                'werewolf_kill': '🐺', 'witch_poison': '☠️', 'witch_heal': '💚',
                'seer_check': '👁️', 'vote': '🗳️', 'eliminate': '💀'
            };
            return icons[actionType] || '✨';
        },

        getActionColor(actionType) {
            const colors = {
                'werewolf_kill': '#dc2626', 'witch_poison': '#7c3aed', 'witch_heal': '#10b981',
                'seer_check': '#3b82f6', 'vote': '#fbbf24', 'eliminate': '#6b7280'
            };
            return colors[actionType] || '#fbbf24';
        }
    }
}