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
            apiKey: '',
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
        gamePhase: '白天讨论',
        currentRound: 1,
        currentTime: '00:00',
        alivePlayers: 6,
        gameSpeed: 3,
        roundInfo: '第1天 - 自由讨论阶段',
        soundEnabled: true,

        // 玩家数据
        players: [
            {
                name: '艾米丽',
                role: 'werewolf',
                alive: true,
                speaking: false,
                avatar: 'https://i.pinimg.com/736x/f3/a4/b5/f3a4b5056518a1b81a0f0e2d4917112e.jpg',
                assignedModel: ''
            },
            {
                name: '杰克',
                role: 'werewolf', 
                alive: true,
                speaking: false,
                avatar: 'https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=100&h=100&fit=crop&crop=face',
                assignedModel: ''
            },
            {
                name: '索菲亚',
                role: 'seer',
                alive: true,
                speaking: true,
                avatar: 'https://images.unsplash.com/photo-1472099645785-5658abf4ff4e?w=100&h=100&fit=crop&crop=face',
                assignedModel: ''
            },
            {
                name: '莉莉',
                role: 'witch',
                alive: true,
                speaking: false,
                avatar: 'https://i.pinimg.com/736x/7a/1a/8b/7a1a8b6721644513374d3b943d27a74a.jpg',
                assignedModel: ''
            },
            {
                name: '汤姆',
                role: 'villager',
                alive: true,
                speaking: false,
                avatar: 'https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=100&h=100&fit=crop&crop=face',
                assignedModel: ''
            },
            {
                name: '安娜',
                role: 'villager',
                alive: false,
                speaking: false,
                avatar: 'https://images.unsplash.com/photo-1438761681033-6461ffad8d80?w=100&h=100&fit=crop&crop=face',
                assignedModel: ''
            }
        ],

        // 聊天记录
        chatLog: [],
        // 事件记录
        recentEvents: [],
        // 历史记录
        gameHistory: [],

        // 计算属性
        get successfulProviders() {
            return this.llmProviders.filter(p => p.status === 'success');
        },

        // 方法
        init() {
            this.$watch('newProvider.provider', (newVal) => {
                const defaults = this.providerDefaults[newVal];
                if (defaults) {
                    this.newProvider.apiUrl = defaults.apiUrl;
                    this.newProvider.modelName = defaults.modelName;
                }
            });

            this.updateTime();
            setInterval(() => this.updateTime(), 1000);
            this.generateDemoData();
            this.createParticles();
            // Demo provider
            this.llmProviders.push({
                id: Date.now(),
                provider: 'deepseek',
                modelName: 'deepseek-chat',
                apiUrl: 'https://api.deepseek.com/chat/completions',
                apiKey: 'demo-key',
                status: 'untested' // untested, success, error
            });
        },

        addProvider() {
            if (!this.newProvider.modelName || !this.newProvider.apiUrl || !this.newProvider.apiKey) {
                alert('请填写所有字段');
                return;
            }
            this.llmProviders.push({
                id: Date.now(),
                ...this.newProvider,
                status: 'untested'
            });
            // Reset form
            this.newProvider = { provider: 'deepseek', modelName: '', apiUrl: '', apiKey: '' };
        },

        deleteProvider(id) {
            this.llmProviders = this.llmProviders.filter(p => p.id !== id);
        },

        async testProvider(id) {
            const provider = this.llmProviders.find(p => p.id === id);
            if (provider) {
                provider.status = 'testing';
                try {
                    const response = await fetch('http://127.0.0.1:8000/api/v1/chat/completions', {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                        },
                        body: JSON.stringify({
                            provider: provider.provider,
                            api_url: provider.apiUrl,
                            api_key: provider.apiKey,
                            model_name: provider.modelName,
                            messages: [{ role: "user", content: "Hello" }]
                        }),
                    });

                    if (response.ok) {
                        provider.status = 'success';
                    } else {
                        provider.status = 'error';
                    }
                } catch (error) {
                    provider.status = 'error';
                }
            }
        },

        getRoleDescription(role) {
            const descriptions = {
                'werewolf': '夜间行动，团队合作',
                'seer': '夜间查验，获取信息',
                'witch': '拥有解药和毒药',
                'villager': '普通村民，推理投票'
            };
            return descriptions[role] || '未知角色';
        },

        updateTime() {
            const now = new Date();
            this.currentTime = now.getHours().toString().padStart(2, '0') + ':' + 
                             now.getMinutes().toString().padStart(2, '0');
        },

        startGame() {
            this.gameStarted = true;
            this.addChatMessage('system', '系统', '游戏开始！');
            this.addEvent('phase', '游戏正式开始');
            this.playSound('day_start');
            this.simulateEnhancedGameplay();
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
                if(chatLog) chatLog.scrollTop = chatLog.scrollHeight;
            }, 100);
        },

        addEvent(type, message) {
            this.recentEvents.unshift({
                type,
                message
            });
            if (this.recentEvents.length > 5) {
                this.recentEvents.pop();
            }
        },

        simulateEnhancedGameplay() {
            if (!this.gameStarted) return;

            const alivePlayersWithAI = this.players.filter(p => p.alive && p.assignedModel);

            if (alivePlayersWithAI.length > 0) {
                const speaker = alivePlayersWithAI[Math.floor(Math.random() * alivePlayersWithAI.length)];
                const model = this.llmProviders.find(p => p.id === speaker.assignedModel);

                if (model) {
                    console.log(`${speaker.name} is thinking with ${model.provider} - ${model.modelName}...`);
                    
                    // Simulate API call and response
                    this.players.forEach(p => p.speaking = false);
                    speaker.speaking = true;

                    setTimeout(() => {
                        const messages = [
                            'I have a strong suspicion about who the werewolf is.',
                            'Let\'s analyze the previous statements carefully.',
                            'I believe we should vote for the most suspicious person.',
                            'My analysis indicates that we should be wary of...'
                        ];
                        this.addChatMessage('ai', speaker.name, messages[Math.floor(Math.random() * messages.length)]);
                        speaker.speaking = false;
                    }, 1500);
                }
            }

            // Continue simulation
            setTimeout(() => this.simulateEnhancedGameplay(), 3000 + Math.random() * 2000);
        },

        generateDemoData() {
            // ... (rest of the demo data generation)
        },

        createParticles() {
            const container = document.getElementById('particleContainer');
            if (!container) return;
            // 创建初始粒子
            for (let i = 0; i < 50; i++) {
                this.createParticle(container);
            }
            
            // 定期创建新粒子
            setInterval(() => {
                if (container.children.length < 100) {
                    this.createParticle(container);
                }
            }, 200);
        },

        createParticle(container) {
            const particle = document.createElement('div');
            particle.className = 'particle';
            
            // 随机位置和延迟
            particle.style.left = Math.random() * 100 + '%';
            particle.style.animationDelay = Math.random() * 10 + 's';
            particle.style.animationDuration = (8 + Math.random() * 4) + 's';
            
            container.appendChild(particle);
            
            // 动画结束后移除粒子
            particle.addEventListener('animationend', () => {
                particle.remove();
            });
        },

        playSound(soundType) {
            if (!this.soundEnabled) return;
            
            // 音效映射表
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
            // ... (rest of the phase switching logic)
        },

        animatePhaseTransition(oldPhase, newPhase) {
            // ... (rest of the phase transition animation logic)
        },

        animatePlayerAction(playerName, actionType) {
            // ... (rest of the player action animation logic)
        },

        getActionDescription(actionType) {
            // ... (rest of the action description logic)
        },

        createActionEffect(playerName, actionType) {
            // ... (rest of the action effect logic)
        },

        getActionIcon(actionType) {
            // ... (rest of the action icon logic)
        },

        getActionColor(actionType) {
            // ... (rest of the action color logic)
        }
    }
}
