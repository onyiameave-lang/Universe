/**
 * chat.js — Universe Ecosystem v7 MYTHIC
 * ChatDrawer: floating popup for agent dashboard pages
 * HeroChatManager: hero → conversation transition for index.html (with back-to-hub)
 */

/* ═══════════════════════════════════════════════════════════════════
   ChatDrawer — slide-in from right, overlays dashboard
═══════════════════════════════════════════════════════════════════ */
function formatReadableMarkdown(raw) {
  let text = String(raw || '');

  // 1. Extract fenced code blocks (```lang ... ```) first so code indentation, comments, and ** operators are preserved intact
  const codeBlocks = [];
  text = text.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    const escCode = String(code || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
    const langBadge = lang
      ? `<div style="display:flex;justify-content:space-between;align-items:center;padding:5px 12px;background:rgba(15,23,42,0.92);border-bottom:1px solid rgba(148,163,184,0.18);font-family:var(--font-mono,monospace);font-size:11px;color:#38bdf8;font-weight:700;letter-spacing:0.04em;text-transform:uppercase">${lang}<span>5-Gate Verified</span></div>`
      : '';
    codeBlocks.push(
      `<div style="margin:10px 0;border-radius:8px;overflow:hidden;border:1px solid rgba(56,189,248,0.28);background:#090d16">${langBadge}<pre style="margin:0;padding:12px 14px;overflow-x:auto;font-family:'JetBrains Mono',monospace;font-size:12px;line-height:1.55;color:#e2e8f0;white-space:pre"><code>${escCode}</code></pre></div>`
    );
    return `\n[[CODE_BLOCK_${idx}]]\n`;
  });

  // 2. Pre-convert multi-line or inline **bold** markers before splitting lines
  text = text.replace(/\*\*([^*\n]+)\*\*/g, '[[B]]$1[[/B]]');
  text = text.replace(/\*([^*\n]+)\*/g, '[[I]]$1[[/I]]');
  // Strip any leftover unmatched ** asterisks so raw asterisks never appear in chat
  text = text.replace(/\*\*+/g, '');

  const esc = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
    .replace(/\[\[B\]\]/g, '<strong>')
    .replace(/\[\[\/B\]\]/g, '</strong>')
    .replace(/\[\[I\]\]/g, '<em>')
    .replace(/\[\[\/I\]\]/g, '</em>');

  const lines = esc.split('\n');
  const out = [];
  let inList = false;

  for (let i = 0; i < lines.length; i++) {
    let line = lines[i].trim();
    if (!line) {
      if (inList) { out.push('</ul>'); inList = false; }
      continue;
    }

    const codeMatch = line.match(/^\[\[CODE_BLOCK_(\d+)\]\]$/);
    if (codeMatch) {
      if (inList) { out.push('</ul>'); inList = false; }
      const blockHtml = codeBlocks[Number(codeMatch[1])] || '';
      out.push(blockHtml);
      continue;
    }

    // Render Codex / AI Studio [[FILE:short_path|full_path|lang|lines|role]] tokens as clickable IDE File Link Cards
    const fileTokenMatch = line.match(/^\[\[FILE:([^\]]+)\]\]$/);
    if (fileTokenMatch) {
      if (inList) { out.push('</ul>'); inList = false; }
      const parts = fileTokenMatch[1].split('|');
      const shortP = parts[0] || parts[1] || 'file';
      const fullP = parts[1] || parts[0] || 'file';
      const langTag = parts[2] || 'Code';
      const lineCnt = parts[3] || '0';
      const roleDesc = parts[4] || '';
      const clickHandler = `if(typeof window.openFileInIde==='function'){window.openFileInIde('${fullP}',true);return false;}`;
      out.push(
        `<a href="veraxis.html?open_file=${encodeURIComponent(fullP)}" onclick="${clickHandler}" ` +
        `style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin:5px 0;padding:7px 11px;border-radius:6px;background:rgba(15,23,42,0.85);border:1px solid rgba(6,182,212,0.35);text-decoration:none;color:#f8fafc;font-family:'JetBrains Mono',monospace;font-size:11.5px;">` +
          `<span style="display:flex;align-items:center;gap:8px;min-width:0;">` +
            `<span style="font-size:9.5px;font-weight:700;padding:2px 6px;border-radius:4px;background:rgba(6,182,212,0.16);color:#22d3ee;">${langTag}</span>` +
            `<strong style="color:#f8fafc;">${shortP}</strong>` +
            (roleDesc ? `<span style="color:#94a3b8;font-size:10.5px;font-family:Inter,sans-serif;">— ${roleDesc}</span>` : '') +
          `</span>` +
          `<span style="color:#22d3ee;font-size:10.5px;font-weight:700;white-space:nowrap;">${lineCnt} lines · Open in IDE →</span>` +
        `</a>`
      );
      continue;
    }

    // Inline formatting: links and code
    line = line
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer" style="color:var(--agent-color,#0ea5e9);text-decoration:underline">$1</a>')
      .replace(/`([^`]+)`/g, '<code style="background:rgba(14,165,233,0.12);padding:1px 5px;border-radius:4px;font-size:0.92em">$1</code>');

    if (line.startsWith('#### ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<div style="font-weight:700;font-size:13.5px;color:var(--text);margin:12px 0 6px;letter-spacing:0.01em">' + line.slice(5) + '</div>');
    } else if (line.startsWith('### ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<div style="font-weight:800;font-size:14.5px;color:var(--agent-color,#0ea5e9);margin:14px 0 6px;border-bottom:1px solid var(--border);padding-bottom:4px">' + line.slice(4) + '</div>');
    } else if (line.startsWith('## ') || line.startsWith('# ')) {
      if (inList) { out.push('</ul>'); inList = false; }
      const txt = line.replace(/^#+\s*/, '');
      out.push('<div style="font-weight:800;font-size:15px;color:var(--text);margin:14px 0 6px">' + txt + '</div>');
    } else if (/^[-•]\s+/.test(line) || /^\d+\.\s+/.test(line)) {
      if (!inList) {
        out.push('<ul style="margin:6px 0 10px 18px;padding:0;display:flex;flex-direction:column;gap:6px">');
        inList = true;
      }
      const itemTxt = line.replace(/^([-•]|\d+\.)\s+/, '');
      out.push('<li style="line-height:1.5">' + itemTxt + '</li>');
    } else {
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<p style="margin:6px 0;line-height:1.55">' + line + '</p>');
    }
  }
  if (inList) out.push('</ul>');
  return out.join('');
}
window.formatReadableMarkdown = formatReadableMarkdown;

class ChatDrawer {
  constructor(agentId, opts = {}) {
    this.agentId = agentId;
    this.opts = {
      drawerSelector:   '#chatDrawer',
      overlaySelector:  '#chatOverlay',
      fabSelector:      '#chatFab',
      messagesSelector: '#chatDrawerMessages',
      emptySelector:    '#chatDrawerEmpty',
      inputSelector:    '#chatDrawerInput',
      sendSelector:     '#chatDrawerSend',
      closeSelector:    '#chatDrawerClose',
      ...opts,
    };
    this.messages = [];
    this.sending  = false;
    this._init();
  }

  _init() {
    this.drawer   = document.querySelector(this.opts.drawerSelector);
    this.overlay  = document.querySelector(this.opts.overlaySelector);
    this.fab      = document.querySelector(this.opts.fabSelector);
    this.msgWrap  = document.querySelector(this.opts.messagesSelector);
    this.empty    = document.querySelector(this.opts.emptySelector);
    this.input    = document.querySelector(this.opts.inputSelector);
    this.sendBtn  = document.querySelector(this.opts.sendSelector);
    this.closeBtn = document.querySelector(this.opts.closeSelector);

    if (!this.drawer) return;

    if (this.fab)      this.fab.addEventListener('click', () => this.open());
    if (this.overlay)  this.overlay.addEventListener('click', () => this.close());
    if (this.closeBtn) this.closeBtn.addEventListener('click', () => this.close());
    if (this.sendBtn)  this.sendBtn.addEventListener('click', () => this._send());

    if (this.input) {
      this.input.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this._send(); }
      });
      this.input.addEventListener('input', () => this._autoGrow());
    }

    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && this.isOpen()) this.close();
    });

    window._chatDrawer = this;
  }

  open() {
    if (!this.drawer) return;
    this.drawer.classList.add('open');
    if (this.overlay) this.overlay.classList.add('visible');
    if (this.input) setTimeout(() => this.input.focus(), 300);
  }

  close() {
    if (!this.drawer) return;
    this.drawer.classList.remove('open');
    if (this.overlay) this.overlay.classList.remove('visible');
  }

  isOpen() { return this.drawer && this.drawer.classList.contains('open'); }

  fillInput(text) {
    if (!this.input) return;
    this.input.value = text;
    this._autoGrow();
    this.open();
    this.input.focus();
  }

  _autoGrow() {
    if (!this.input) return;
    this.input.style.height = 'auto';
    this.input.style.height = Math.min(this.input.scrollHeight, 120) + 'px';
  }

  async _send() {
    if (!this.input || this.sending) return;
    const text = this.input.value.trim();
    if (!text) return;

    this.input.value = '';
    this._autoGrow();
    this._addMessage('user', text);
    this._showTyping();
    this.sending = true;
    if (this.sendBtn) this.sendBtn.disabled = true;

    const reply = await chatAgent(this.agentId, text);

    this._hideTyping();
    this.sending = false;
    if (this.sendBtn) this.sendBtn.disabled = false;

    this._addMessage('agent',
      reply === null
        ? 'The backend is still working or reconnecting. Please try again in a moment.'
        : reply
    );
    if (typeof window.onVeraxisChatComplete === 'function') {
      window.onVeraxisChatComplete();
    }
  }

  _addMessage(role, text) {
    const now = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    this.messages.push({ role, text, time: now });
    if (this.empty) this.empty.style.display = 'none';

    const div = document.createElement('div');
    div.className = `chat-msg ${role}`;
    const bodyHtml = role === 'agent' ? formatReadableMarkdown(text) : this._escape(text);
    div.innerHTML = `
      <div class="chat-bubble">${bodyHtml}</div>
      <div class="chat-msg-time">${now}</div>`;
    if (this.msgWrap) {
      this.msgWrap.appendChild(div);
      this.msgWrap.scrollTop = this.msgWrap.scrollHeight;
    }
  }

  _showTyping() {
    if (!this.msgWrap) return;
    const div = document.createElement('div');
    div.className = 'chat-msg agent';
    div.id = '_typing';
    div.innerHTML = `<div class="chat-bubble chat-typing">
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
    </div>`;
    this.msgWrap.appendChild(div);
    this.msgWrap.scrollTop = this.msgWrap.scrollHeight;
  }

  _hideTyping() {
    const el = document.getElementById('_typing');
    if (el) el.remove();
  }

  _escape(str) {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/\n/g, '<br>');
  }
}

/* ═══════════════════════════════════════════════════════════════════
   HeroChatManager — index.html hero ↔ conversation
   NEW: back-to-hub button restores hero + agent cards
═══════════════════════════════════════════════════════════════════ */
class HeroChatManager {
  constructor(opts = {}) {
    this.agentId      = opts.agentId      || 'nexus';
    this.heroSection  = document.getElementById(opts.heroId      || 'heroSection');
    this.convSection  = document.getElementById(opts.convId      || 'convSection');
    this.heroInput    = document.getElementById(opts.heroInputId  || 'heroInput');
    this.heroSend     = document.getElementById(opts.heroSendId   || 'heroSend');
    this.convMessages = document.getElementById(opts.convMsgId    || 'convMessages');
    this.convInput    = document.getElementById(opts.convInputId  || 'convInput');
    this.convSend     = document.getElementById(opts.convSendId   || 'convSend');
    this.backBtn      = document.getElementById(opts.backBtnId    || 'backToHubBtn');
    this.sending      = false;
    this._init();
  }

  _init() {
    if (this.heroSend) this.heroSend.addEventListener('click', () => this._heroSend());
    if (this.heroInput) {
      this.heroInput.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this._heroSend(); }
      });
      this.heroInput.addEventListener('input', () => this._autoGrow(this.heroInput));
    }

    if (this.convSend) this.convSend.addEventListener('click', () => this._convSend());
    if (this.convInput) {
      this.convInput.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this._convSend(); }
      });
      this.convInput.addEventListener('input', () => this._autoGrow(this.convInput));
    }

    // Back-to-hub button
    if (this.backBtn) {
      this.backBtn.addEventListener('click', () => this._backToHub());
    }
  }

  _autoGrow(el) {
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 160) + 'px';
  }

  async _heroSend() {
    if (!this.heroInput || this.sending) return;
    const text = this.heroInput.value.trim();
    if (!text) return;
    this.heroInput.value = '';
    this._autoGrow(this.heroInput);
    this._transitionToConv();
    this._addMessage('user', text);
    this._showTyping();
    this.sending = true;
    const reply = await chatAgent(this.agentId, text);
    this._hideTyping();
    this.sending = false;
    this._addMessage('agent',
      reply ?? 'The backend is still working or reconnecting. Please try again in a moment.'
    );
  }

  async _convSend() {
    if (!this.convInput || this.sending) return;
    const text = this.convInput.value.trim();
    if (!text) return;
    this.convInput.value = '';
    this._autoGrow(this.convInput);
    this._addMessage('user', text);
    this._showTyping();
    this.sending = true;
    const reply = await chatAgent(this.agentId, text);
    this._hideTyping();
    this.sending = false;
    this._addMessage('agent',
      reply ?? 'The backend is still working or reconnecting. Please try again in a moment.'
    );
  }

  _transitionToConv() {
    if (this.heroSection) {
      this.heroSection.style.transition = 'opacity 0.35s ease, transform 0.35s ease';
      this.heroSection.style.opacity    = '0';
      this.heroSection.style.transform  = 'translateY(-20px)';
      setTimeout(() => { this.heroSection.style.display = 'none'; }, 350);
    }
    if (this.convSection) {
      this.convSection.style.display = 'flex';
      setTimeout(() => { this.convSection.style.opacity = '1'; }, 50);
    }
  }

  _backToHub() {
    // Clear conversation messages
    if (this.convMessages) this.convMessages.innerHTML = '';

    // Hide conversation
    if (this.convSection) {
      this.convSection.style.opacity = '0';
      setTimeout(() => { this.convSection.style.display = 'none'; }, 300);
    }

    // Restore hero
    if (this.heroSection) {
      this.heroSection.style.display = 'flex';
      this.heroSection.style.transform = 'translateY(0)';
      setTimeout(() => {
        this.heroSection.style.opacity = '1';
        if (this.heroInput) this.heroInput.focus();
      }, 50);
    }
  }

  _addMessage(role, text) {
    if (!this.convMessages) return;
    const now = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const div = document.createElement('div');
    div.className = `chat-msg ${role}`;
    const bodyHtml = role === 'agent' ? formatReadableMarkdown(text) : this._escape(text);
    div.innerHTML = `
      <div class="chat-bubble">${bodyHtml}</div>
      <div class="chat-msg-time">${now}</div>`;
    this.convMessages.appendChild(div);
    this.convMessages.scrollTop = this.convMessages.scrollHeight;
  }

  _showTyping() {
    if (!this.convMessages) return;
    const div = document.createElement('div');
    div.className = 'chat-msg agent';
    div.id = '_heroTyping';
    div.innerHTML = `<div class="chat-bubble chat-typing">
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
      <span class="typing-dot"></span>
    </div>`;
    this.convMessages.appendChild(div);
    this.convMessages.scrollTop = this.convMessages.scrollHeight;
  }

  _hideTyping() {
    const el = document.getElementById('_heroTyping');
    if (el) el.remove();
  }

  _escape(str) {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/\n/g, '<br>');
  }
}

/* ═══════════════════════════════════════════════════════════════════
   Legacy AgentChat stub (backward compat)
═══════════════════════════════════════════════════════════════════ */
class AgentChat {
  constructor(agentId, opts = {}) {
    if (document.querySelector('#chatDrawer')) {
      this._drawer = new ChatDrawer(agentId, {
        messagesSelector: opts.messagesId ? `#${opts.messagesId}` : '#chatDrawerMessages',
        inputSelector:    opts.inputId    ? `#${opts.inputId}`    : '#chatDrawerInput',
        sendSelector:     opts.sendId     ? `#${opts.sendId}`     : '#chatDrawerSend',
      });
    }
  }
  _fillInput(text) { if (this._drawer) this._drawer.fillInput(text); }
}

/* ═══════════════════════════════════════════════════════════════════
   On-Page Agent Chat Studio & Drawer Markdown Upgrade for All Agent Pages
═══════════════════════════════════════════════════════════════════ */
const AGENT_STUDIO_PROFILES = {
  oracle: {
    name: 'Oracle',
    subtitle: 'Your trading specialist — switch between MetaTrader 5 (MT5) and cTrader above, or ask about today\'s profit, win rate, and trades in plain English',
    welcome: 'Hello! I am **Oracle**, your trading specialist. You can click the **MetaTrader 5 (MT5)** or **cTrader Account** buttons above to inspect each broker account separately, or ask me in plain English: **"How much did we make today?"**, **"Compare our MT5 trades and cTrader trades"**, **"What is our win rate?"**, or **"What pairs are we watching right now?"**',
    prompts: [
      { label: 'How Much Did We Make Today?', text: 'How much money did we make today across our trades?' },
      { label: 'MT5 vs cTrader Account Results', text: 'Compare our MetaTrader 5 (MT5) trades and cTrader account results' },
      { label: 'Win Rate by Currency Pair', text: 'Break down our win rate by currency pair in plain English' },
      { label: 'How You Protect Our Account', text: 'How do you pick entry points and protect our account from bad trades?' },
    ],
  },
  pulse: {
    name: 'Pulse',
    subtitle: 'Your social media specialist — see what traders and investors are posting today in plain English',
    welcome: 'Hello! I am **Pulse**. I read live posts from traders and finance discussions across **Mastodon, Bluesky, and HackerNews** so you can ask **who posted what today** and whether people online are feeling optimistic or cautious about the markets.',
    prompts: [
      { label: 'Who Posted What Today?', text: 'What is happening on social media accounts right now — who posted this and who posted that?' },
      { label: 'Markets & Trading Posts', text: 'Who posted about markets, finance, or trading today?' },
      { label: 'Is the Crowd Optimistic or Cautious?', text: 'What is the overall social media mood right now?' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  sentinel: {
    name: 'Sentinel',
    subtitle: 'Your world & financial news specialist — tracking major headlines across BBC, CNBC, WSJ, Al Jazeera, MarketWatch & OilPrice',
    welcome: 'Hello! I am **Sentinel**. I watch live world and financial news headlines across **BBC, CNBC, Wall Street Journal, Al Jazeera, MarketWatch, and OilPrice** and explain how today\'s news affects currencies, gold, and stocks.',
    prompts: [
      { label: 'World News Today', text: "What's happening in the news in the world today?" },
      { label: 'Interest Rates & Inflation News', text: 'What are the biggest economy and inflation headlines today?' },
      { label: 'Financial & Energy Headlines', text: 'Show me the latest financial markets and oil news headlines' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  aegis: {
    name: 'Aegis',
    subtitle: 'Governance assistant. Check recorded policy and ledger diagnostics; enforcement must be verified from Oracle decision records.',
    welcome: 'Hello! I am **Aegis**, the ecosystem governance and safety agent. Ask me about recorded policy checks or audit evidence. I will report unavailable whenever the relevant audit record is missing.',
    prompts: [
      { label: 'Is Our Account Safe?', text: 'Is our trading account safe right now and how do your safety rules protect our money?' },
      { label: 'Why Were Weak Trades Skipped?', text: 'How many weak or risky trade setups did you block to protect our balance?' },
      { label: 'All 9 Agents Health Check', text: 'Are all 9 agents passing their daily safety check?' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  forge: {
    name: 'Forge',
    subtitle: 'Your strategy trainer — reviews our last trading session, learns from mistakes, and tests strategies before Oracle trades them',
    welcome: 'Hello! I am **Forge**, the strategy training and evaluation agent. Ask about recorded candidates, experiment results, or their current evaluation status. Candidate records alone do not prove a strategy is profitable or approved.',
    prompts: [
      { label: 'Review Our Last Trading Session', text: 'Tell me about the last trading session we just did and how our trades performed' },
      { label: 'How We Train & Test Strategies', text: 'How do you test trading strategies in plain English before Oracle uses them?' },
      { label: 'What Did We Learn From Past Trades?', text: 'What lessons did the Mistake Clinic learn from our recent sessions?' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  chronicle: {
    name: 'Chronicle',
    subtitle: 'Our shared team memory — remembers every lesson learned, past trade, and research answer in plain English',
    welcome: 'Hello! I am **Chronicle**, the ecosystem memory service. I can show records that are actually present in the connected store; missing or unverified records will be identified as such.',
    prompts: [
      { label: 'What Lessons Have We Learned?', text: 'What key trading and research lessons are saved in our shared Chronicle memory?' },
      { label: 'How All 9 Agents Share Memory', text: 'How do all 9 agents share what they learn through Chronicle?' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  nexus: {
    name: 'Nexus',
    subtitle: 'Your team coordinator — ask any question in plain English and Nexus will bring in the right specialist automatically',
    welcome: 'Hello! I am **Nexus**, the team coordinator for all **9 agents**. Ask me any question in everyday English — whether it\'s **"How much did we make today?"**, **"What\'s happening in world news?"**, or any general question — and I will coordinate the answer for you.',
    prompts: [
      { label: 'How Much Did We Make Today?', text: 'How much did we make today?' },
      { label: 'Full Team Status in Plain English', text: 'Give me an overview of how all 9 agents are doing right now' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  genesis: {
    name: 'Genesis',
    subtitle: 'Your Agent Factory & Durable Capability Control-Plane — synthesizes versioned specs, bounded coding-worker artifacts, and sandbox builds under 8-stage governance',
    welcome: 'Hello! I am **Genesis**, the Agent Factory & Capability Builder in the 8-Stage Durable Control Plane. You can open a new capability case below, or ask me in plain English: **"What active capability cases are in the 8-stage pipeline?"**, **"How do all 6 control-plane agents work together?"**, or **"What does the 16-field durable handoff enforce?"**',
    prompts: [
      { label: 'Active 8-Stage Capability Cases', text: 'What active capability cases and synthesized artifacts are in the 8-stage control plane right now?' },
      { label: 'How the 6 Agents Coordinate', text: 'How do Genesis, Nexus, Atlas, Forge, Aegis, and Chronicle work together in the durable control plane?' },
      { label: '16-Field Handoff & Canary Rules', text: 'What are the 16 required fields in the durable inter-agent handoff contract and how does canary rollback work?' },
      { label: 'What Do You Do?', text: 'What do you do?' },
    ],
  },
  veraxis: {
    name: 'Veraxis',
    subtitle: 'Your Institutional Software Engineering & CEGIS Coding Agent — ask Veraxis to build a Task Manager, Rate Limiter, Cache Engine, or Orderbook and watch it run all 5 sandbox gates live',
    welcome: 'Hello! I am **Veraxis**, the Institutional Neuro-Symbolic Software Engineering & CEGIS Coding Agent. Ask me to **build a task manager**, **build a token-bucket rate limiter and circuit breaker**, **build an LRU + TTL cache**, or **build a price-time priority limit orderbook** — I will synthesize the full Python implementation, write the blinded owner acceptance test suite, verify all 5 isolated worktree sandbox gates, and load the code directly into the Sandbox Workbench below!',
    prompts: [
      { label: 'Build a Task Manager (5-Gate Sandbox)', text: 'build a task manager' },
      { label: 'Build a Rate Limiter & Circuit Breaker', text: 'build a token-bucket rate limiter and circuit breaker' },
      { label: 'Build an LRU + TTL Cache Engine', text: 'build an LRU cache with TTL expiration' },
      { label: 'Build a Price-Time Limit Orderbook', text: 'build a price-time priority limit orderbook matching engine' },
    ],
  },
};

function renderCrossAgentReferralCards(referrals) {
  if (!Array.isArray(referrals) || referrals.length === 0) return '';
  const escape = (value) => String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const cards = referrals.slice(0, 3).map((r) => {
    const toAgent = String(r.to_agent || 'nexus').toLowerCase();
    const title = escape(r.to_agent_title || toAgent.toUpperCase());
    const reason = escape(r.reason || 'Ask this specialist for more details.');
    const hrefAgent = /^[a-z0-9_-]+$/.test(toAgent) ? toAgent : 'nexus';
    return `
      <div class="agent-referral-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
          <span style="font-weight:700;font-size:12.5px;color:var(--agent-color,#0284c7)">${title}</span>
          <a href="${hrefAgent}.html" class="agent-referral-link">Talk to ${title} →</a>
        </div>
        <div style="font-size:11.5px;color:var(--text-secondary,#334155);line-height:1.45">${reason}</div>
      </div>
    `;
  }).join('');
  return `
    <div style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border)">
      <div style="font-size:11px;font-weight:700;color:var(--text-muted,#475569);margin-bottom:8px">Related Specialists You Can Talk To:</div>
      <div style="display:flex;flex-wrap:wrap;gap:10px">${cards}</div>
    </div>
  `;
}
window.renderCrossAgentReferralCards = renderCrossAgentReferralCards;

function renderCompactDagTraceBadge(trace) {
  if (!trace || !Array.isArray(trace.dag_levels)) return '';
  const escape = (value) => String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const gate = trace.aegis_policy_gate || {};
  const cons = trace.provenance_consensus || {};
  const wb = trace.chronicle_writeback || {};
  const qual = (trace.quality_signal || {}).quality_score;
  const consulted = (trace.consulted_agents || []).map((a) => escape(String(a).charAt(0).toUpperCase() + String(a).slice(1))).join(', ');
  const lvlText = trace.dag_levels.map((l) => `${escape(l.level_name || 'Level unavailable')} [${(l.nodes || []).map((n) => escape(n.agent_title || n.agent || 'Agent unavailable')).join(', ')}]`).join(' → ');
  const latency = Number.isFinite(Number(trace.total_latency_ms)) ? `${escape(trace.total_latency_ms)}ms` : 'latency unavailable';
  const savedState = wb.tier2_promoted_to_reusable_knowledge === true
    ? 'Tier-2 promotion recorded'
    : wb.tier2_promoted_to_reusable_knowledge === false ? 'Tier-1 trace only' : 'Memory state unavailable';
  return `
    <details class="agent-trace-details">
      <summary style="cursor:pointer;font-weight:600;color:var(--text-secondary,#334155);outline:none">
        Coordinated with ${consulted || 'agent list unavailable'} in ${latency} <span style="opacity:0.8;font-weight:400">(view technical routing details)</span>
      </summary>
      <div style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--text-secondary,#334155)">
        <div><strong>Trace ID:</strong> <code>${escape(trace.trace_id || 'Unavailable')}</code> · <strong>Route:</strong> ${lvlText}</div>
        <div><strong>Provenance sources:</strong> ${cons.unique_provenance_sources_count ?? 'Unavailable'} (${cons.shared_sources_deduplicated_count ?? 'Unavailable'} duplicates recorded) · <strong>Quality score:</strong> ${qual != null && Number.isFinite(Number(qual)) ? Number(qual).toFixed(2) : 'Unavailable'}</div>
        <div><strong>Safety Gate:</strong> ${escape(gate.status || 'Unavailable')} · <strong>Memory:</strong> ${savedState}</div>
      </div>
    </details>
  `;
}
window.renderCompactDagTraceBadge = renderCompactDagTraceBadge;

function initAgentPageStudio() {
  const agentId = (
    (document.body && document.body.getAttribute('data-agent')) ||
    (typeof AGENT_ID !== 'undefined' ? String(AGENT_ID) : '')
  ).toLowerCase();

  // 1. Format any new agent messages added to #chatMessages drawer with Markdown on ALL pages
  const chatMsgEl = document.getElementById('chatMessages');
  if (chatMsgEl && typeof MutationObserver !== 'undefined') {
    const obs = new MutationObserver((mutations) => {
      for (const m of mutations) {
        m.addedNodes.forEach((node) => {
          if (node.nodeType === 1 && node.classList && node.classList.contains('agent')) {
            const bubble = node.querySelector('.chat-bubble');
            if (bubble && !bubble.querySelector('.chat-typing') && !bubble.dataset.mdFormatted) {
              bubble.dataset.mdFormatted = '1';
              bubble.innerHTML = formatReadableMarkdown(bubble.textContent || '');
            }
          }
        });
      }
    });
    obs.observe(chatMsgEl, { childList: true });
  }

  // Skip pages that already have their own dedicated on-page chat console right below .kpi-grid
  if (!agentId || agentId === 'atlas' || agentId === 'nexus' || agentId === 'pulse' || agentId === 'forge') return;

  // 2. Mount an interactive On-Page Chat Studio right below .kpi-grid so users can chat directly on the page
  const kpiGrid = document.querySelector('.kpi-grid');
  if (!kpiGrid || document.getElementById('agentOnPageStudio')) return;

  const profile = AGENT_STUDIO_PROFILES[agentId] || {
    name: agentId.toUpperCase(),
    subtitle: `Chat directly with ${agentId.toUpperCase()} in natural English`,
    welcome: `Hello! I am **${agentId.toUpperCase()}**. Ask me what I do or about my live telemetry!`,
    prompts: [{ label: 'What Do You Do?', text: 'What do you do?' }],
  };

  const studioCard = document.createElement('div');
  studioCard.className = 'card agent-studio-card';
  studioCard.id = 'agentOnPageStudio';
  studioCard.style.marginBottom = '18px';
  studioCard.style.border = '1px solid var(--agent-color, #0284c7)';

  const pillsHtml = profile.prompts
    .map(
      (p) =>
        `<button type="button" class="agent-quick-pill" data-prompt="${p.text.replace(/"/g, '&quot;')}">${p.label}</button>`
    )
    .join('');

  studioCard.innerHTML = `
    <div class="card-header" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
      <div>
        <div class="card-title">Chat Directly with ${profile.name} — Human-Readable Console</div>
        <div style="font-size:12px;color:var(--text-secondary,#334155);margin-top:2px">${profile.subtitle}</div>
      </div>
      <span class="agent-studio-badge">Chronicle Memory + Nexus DAG Connected</span>
    </div>
    <div class="card-body" style="padding:14px 18px">
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">
        ${pillsHtml}
      </div>
      <div id="agentStudioTranscript" class="agent-studio-transcript">
        <div class="agent-studio-welcome">
          <span class="agent-studio-speaker">${profile.name}:</span>
          <div style="margin-top:4px;color:var(--text,#0f172a)">${formatReadableMarkdown(profile.welcome)}</div>
        </div>
      </div>
      <div style="display:flex;gap:8px">
        <input id="agentStudioInput" class="agent-studio-input" type="text" placeholder="Say hi, ask '${profile.prompts[0]?.text || 'What do you do?'}', or ask any question..." />
        <button id="agentStudioSendBtn" class="agent-studio-send-btn" type="button">Ask ${profile.name}</button>
      </div>
    </div>
  `;

  kpiGrid.parentNode.insertBefore(studioCard, kpiGrid.nextSibling);

  const transcript = document.getElementById('agentStudioTranscript');
  const inputEl = document.getElementById('agentStudioInput');
  const sendBtn = document.getElementById('agentStudioSendBtn');

  async function sendStudioQuestion(customText) {
    const q = (customText || (inputEl ? inputEl.value : '') || '').trim();
    if (!q || !transcript) return;
    if (!customText && inputEl) inputEl.value = '';

    const uDiv = document.createElement('div');
    uDiv.className = 'agent-studio-msg-user';
    uDiv.innerHTML = `<strong>You:</strong> ${q.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}`;
    transcript.appendChild(uDiv);

    const loadDiv = document.createElement('div');
    loadDiv.style.cssText = 'margin:10px 0;color:var(--text-secondary,#334155);font-style:italic';
    loadDiv.textContent = `${profile.name} is checking Chronicle memory and live telemetry...`;
    transcript.appendChild(loadDiv);
    transcript.scrollTop = transcript.scrollHeight;

    try {
      const base = (typeof CONFIG !== 'undefined' && CONFIG.API_BASE) ? CONFIG.API_BASE : window.location.origin;
      const r = await fetch(`${base}/agents/${agentId}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: q }),
      });
      const d = await r.json();
      loadDiv.remove();

      const aDiv = document.createElement('div');
      aDiv.className = 'agent-studio-msg-agent';
      const replyText = d.reply || d.response || d.message || 'Done.';
      const referralsHtml = renderCrossAgentReferralCards(d.referrals || []);
      const traceHtml = renderCompactDagTraceBadge(d.trace);
      aDiv.innerHTML = `<div class="agent-studio-speaker" style="margin-bottom:6px">${profile.name}</div><div style="color:var(--text,#0f172a)">${formatReadableMarkdown(replyText)}</div>${traceHtml}${referralsHtml}`;
      transcript.appendChild(aDiv);
      transcript.scrollTop = transcript.scrollHeight;
      if (typeof window.onVeraxisChatComplete === 'function') {
        window.onVeraxisChatComplete();
      }
    } catch (e) {
      loadDiv.textContent = `Could not reach ${profile.name} chat endpoint: ` + (e.message || e);
    }
  }

  if (sendBtn) sendBtn.addEventListener('click', () => sendStudioQuestion());
  if (inputEl) {
    inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') sendStudioQuestion();
    });
  }
  studioCard.querySelectorAll('.agent-quick-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      const promptText = btn.getAttribute('data-prompt');
      if (promptText) sendStudioQuestion(promptText);
    });
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initAgentPageStudio);
} else {
  initAgentPageStudio();
}

