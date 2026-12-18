<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  ArrowDown,
  Bot,
  Brain,
  Check,
  ChevronDown,
  Copy,
  Cpu,
  Globe,
  History,
  MessageSquarePlus,
  Minimize2,
  Paperclip,
  Send,
  Square,
  Zap,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import MarkdownViewer from '@/components/base/MarkdownViewer.vue';
import ChatStarterPrompts from '@/components/chat/ChatStarterPrompts.vue';
import { useApi } from '@/composables/useApi';
import { useChatStream, type AgentSessionRow } from '@/composables/useChatStream';
import { useAuthStore, type UserInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

const props = defineProps<{
  selectedAgentId?: string;
}>();

const route = useRoute();
const router = useRouter();
const { request } = useApi();
const auth = useAuthStore();
const ui = useUiStore();
const chat = useChatStream();
const ws = useVillageWs();

const agents = ref<VillageAgent[]>([]);
const sessions = ref<AgentSessionRow[]>([]);
const residents = ref<UserInfo[]>([]);
const sessionFilterUserId = ref<string>('all');
const activeAgentId = ref<string>(
  props.selectedAgentId || String(route.query.agent ?? 'master'),
);
const historyOpen = ref(false);
const agentMenuOpen = ref(false);
const agentDropdownEl = ref<HTMLElement | null>(null);
const draft = ref('');
const uploading = ref(false);
const draggingFile = ref(false);
const attachments = ref<Array<{ file_id: string; filename: string }>>([]);
const messagesEl = ref<HTMLElement | null>(null);

watch(
  () => props.selectedAgentId,
  (nextId) => {
    if (nextId && nextId !== activeAgentId.value) {
      void selectAgent(nextId);
    }
  },
);

const sortedAgents = computed(() =>
  [...agents.value].sort((a, b) => {
    if (a.id === 'master') return -1;
    if (b.id === 'master') return 1;
    return a.name.localeCompare(b.name);
  }),
);

const activeAgent = computed<VillageAgent | undefined>(() =>
  agents.value.find((a) => a.id === activeAgentId.value),
);

const starterPrompts = computed<string[]>(() => {
  const id = activeAgentId.value;
  if (id === 'master') {
    return [
      'Which specialist bots are online right now?',
      'Help me plan my top 3 priorities today',
      'Summarize what you can do for me',
    ];
  }
  if (id.includes('browser')) {
    return [
      'Explain what sites you are allowed to visit',
      'Check example.com and summarize the page',
    ];
  }
  if (id.includes('memory')) {
    return [
      'What do you currently remember about me?',
      'Remember that my preferred timezone is Asia/Kolkata',
    ];
  }
  return ['What tools do you have available?', 'Give me a quick status check'];
});

function agentIcon(a: VillageAgent) {
  if (a.id === 'master') return Cpu;
  if (a.id.includes('browser') || a.category === 'research') return Globe;
  if (a.id.includes('memory') || a.category === 'memory') return Brain;
  return Bot;
}

const copiedMsgId = ref<string | null>(null);

async function copyMessage(id: string, content: string) {
  try {
    await navigator.clipboard.writeText(content);
    copiedMsgId.value = id;
    setTimeout(() => {
      if (copiedMsgId.value === id) copiedMsgId.value = null;
    }, 1500);
  } catch {
    ui.showToast('Failed to copy message', 'danger');
  }
}

const approvalStates = ref<Record<string, 'busy' | 'approved' | 'denied'>>({});

function extractApprovalId(role: string, content: string): string | null {
  if (role !== 'assistant') return null;
  const m = content.match(/\b(apr_[0-9A-Za-z]+)\b/);
  return m ? m[1] : null;
}

async function decideInlineApproval(approvalId: string, decision: 'approve' | 'deny') {
  approvalStates.value[approvalId] = 'busy';
  try {
    const list = await request<{ items: Array<{ id: string; tool_args_hash: string }> }>('/api/v1/approvals');
    const row = (list.items ?? []).find((a) => a.id === approvalId);
    if (!row) {
      throw new Error('Approval no longer pending or already resolved');
    }
    const apiDecision = decision === 'approve' ? 'approved' : 'denied';
    const res = await request<{ reply?: string; resume_error?: string }>(
      `/api/v1/approvals/${encodeURIComponent(approvalId)}/resolve`,
      {
        method: 'POST',
        idempotent: true,
        body: JSON.stringify({
          decision: apiDecision,
          tool_args_hash: row.tool_args_hash,
        }),
      },
    );
    approvalStates.value[approvalId] = apiDecision;
    if (res.reply) {
      chat.messages.value.push({
        id: `apr-reply-${Date.now()}`,
        role: 'assistant',
        content: res.reply,
        ts: new Date().toISOString(),
      });
      scrollToBottom();
    }
    if (res.resume_error) {
      ui.showToast(`Approval saved, but resume failed: ${res.resume_error}`, 'danger');
    } else {
      ui.showToast(
        decision === 'approve' ? 'Approved and executed' : 'Action denied',
        decision === 'approve' ? 'success' : 'info',
      );
    }
  } catch (err) {
    delete approvalStates.value[approvalId];
    ui.showToast((err as Error).message, 'danger');
  }
}

function cleanDisplayContent(role: string, content: string): string {
  if (role !== 'assistant') return content;
  return content.replace(/^\s*\[Speaker:[^\]]*\]\s*\n?/i, '');
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function scrollToBottom() {
  void nextTick(() => {
    if (messagesEl.value) {
      messagesEl.value.scrollTop = messagesEl.value.scrollHeight;
    }
  });
}

async function loadAgents() {
  try {
    const res = await request<{ items: VillageAgent[] }>('/api/v1/agents');
    agents.value = res.items.filter(
      (a) => a.category !== 'minion' && a.category !== 'scout' && a.category !== 'soul_planner',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadResidents() {
  if (auth.isChild) return;
  try {
    const res = await request<{ items: UserInfo[] }>('/api/v1/users/directory');
    residents.value = res.items;
  } catch {
    residents.value = [];
  }
}

function residentNameFor(userId?: string): string {
  if (!userId) return '';
  const match = residents.value.find((r) => r.id === userId);
  return match ? match.display_name : '';
}

async function loadSessions(agentId: string) {
  try {
    const uid =
      sessionFilterUserId.value === 'mine'
        ? auth.currentUser?.id
        : sessionFilterUserId.value !== 'all'
          ? sessionFilterUserId.value
          : undefined;
    const qs = uid ? `&user_id=${encodeURIComponent(uid)}` : '';
    const res = await request<{ items?: AgentSessionRow[]; sessions?: AgentSessionRow[] }>(
      `/api/v1/agents/${encodeURIComponent(agentId)}/sessions?limit=25${qs}`,
    );
    sessions.value = res.items ?? res.sessions ?? [];
  } catch {
    sessions.value = [];
  }
}

async function selectAgent(agentId: string) {
  agentMenuOpen.value = false;
  if (agentId === activeAgentId.value) return;
  activeAgentId.value = agentId;
  compactedTokensAfter.value = null;
  chat.resetSession();
  await loadSessions(agentId);
}

function onDocClick(ev: MouseEvent) {
  if (
    agentMenuOpen.value &&
    agentDropdownEl.value &&
    !agentDropdownEl.value.contains(ev.target as Node)
  ) {
    agentMenuOpen.value = false;
  }
}

function onDocKeydown(ev: KeyboardEvent) {
  if (agentMenuOpen.value && ev.key === 'Escape') {
    agentMenuOpen.value = false;
  }
}

function startNewChat() {
  chat.resetSession();
  compactedTokensAfter.value = null;
  draft.value = '';
  attachments.value = [];
  void nextTick(() => autoResizeTextarea());
  historyOpen.value = false;
}

async function openSession(sessId: string) {
  historyOpen.value = false;
  compactedTokensAfter.value = null;
  await chat.loadSession(activeAgentId.value, sessId);
  scrollToBottom();
}

const queuedMessages = ref<Array<{ id: number; text: string }>>([]);
let nextQueueId = 1;
type ThinkingMode = 'fast' | 'butler' | 'deep';
const THINKING_MODE_KEY = 'alberto_thinking_mode';
const savedThinkingMode = localStorage.getItem(THINKING_MODE_KEY);
const thinkingMode = ref<ThinkingMode>(
  savedThinkingMode === 'fast' || savedThinkingMode === 'butler' || savedThinkingMode === 'deep'
    ? savedThinkingMode
    : 'butler',
);

function cycleThinkingMode() {
  if (thinkingMode.value === 'fast') thinkingMode.value = 'butler';
  else if (thinkingMode.value === 'butler') thinkingMode.value = 'deep';
  else thinkingMode.value = 'fast';
  localStorage.setItem(THINKING_MODE_KEY, thinkingMode.value);
}

const thinkingMeta = computed(() => {
  const isDirectBot = activeAgentId.value !== 'master';
  if (thinkingMode.value === 'fast') {
    return {
      label: 'Fast',
      enableThinking: false,
      enableSubagentThinking: false,
      title: isDirectBot
        ? 'Think: Fast (thinking off for this bot — fastest). Click to switch to Butler.'
        : 'Think: Fast (all off — fastest responses). Click to switch to Butler.',
    };
  }
  if (thinkingMode.value === 'deep') {
    return {
      label: 'Deep',
      enableThinking: true,
      enableSubagentThinking: true,
      title: isDirectBot
        ? 'Think: Deep (thinking on for this bot). Click to switch to Fast.'
        : 'Think: Deep (Butler + sub-agents both think — slowest). Click to switch to Fast.',
    };
  }
  return {
    label: 'Butler',
    enableThinking: true,
    enableSubagentThinking: false,
    title: isDirectBot
      ? 'Think: Butler (thinking on for direct bot chat; sub-agents fast when routed via Butler). Click to switch to Deep.'
      : 'Think: Butler (Butler thinks, sub-agents fast — default). Click to switch to Deep.',
  };
});
const compacting = ref(false);
const compactedTokensAfter = ref<number | null>(null);
const textareaEl = ref<HTMLTextAreaElement | null>(null);
const showScrollDown = ref(false);

function autoResizeTextarea() {
  const el = textareaEl.value;
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
}

function onThreadScroll() {
  const el = messagesEl.value;
  if (!el) return;
  const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  showScrollDown.value = distFromBottom > 120;
}

function resolveContextWindow(modelName?: string | null): number {
  const m = (modelName || '').toLowerCase();
  if (m.includes('gemini')) return 1_000_000;
  if (m.includes('claude')) return 200_000;
  if (m.includes('gpt-4') || m.includes('gpt-5') || m.includes('o3') || m.includes('o4')) {
    return 128_000;
  }
  return 32_768;
}

function formatCompactTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

const contextStats = computed(() => {
  const maxTokens = resolveContextWindow(activeAgent.value?.model_name);
  const msgs = chat.messages.value;
  let usedTokens = 0;
  let exact = false;

  if (compactedTokensAfter.value !== null) {
    usedTokens = compactedTokensAfter.value;
    exact = false;
  } else {
    // Prefer the most recent assistant message's exact prompt + completion token count
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i];
      if (m && m.role === 'assistant' && typeof m.promptTokens === 'number' && m.promptTokens > 0) {
        usedTokens = m.promptTokens + (m.tokens ?? 0);
        exact = Boolean(m.tokensExact);
        // Add rough estimate for any newer messages after that turn
        for (let j = i + 1; j < msgs.length; j++) {
          usedTokens += Math.max(1, Math.ceil((msgs[j]?.content.length ?? 0) / 4));
        }
        break;
      }
    }
    if (usedTokens === 0 && msgs.length > 0) {
      for (const m of msgs) {
        usedTokens += Math.max(1, Math.ceil(m.content.length / 4));
      }
    }
  }

  const pct = Math.min(100, Math.round((usedTokens / maxTokens) * 100));
  const tone: 'ok' | 'warn' | 'high' = pct >= 80 ? 'high' : pct >= 60 ? 'warn' : 'ok';
  const label = compacting.value ? '…' : `${pct}%`;
  const canCompact = Boolean(chat.sessionId.value) && msgs.length > 4 && !chat.streaming.value;
  const title = `Context fill: ${exact ? '' : '~'}${formatCompactTokens(usedTokens)} / ${formatCompactTokens(maxTokens)} tokens (${pct}%)${canCompact ? ' — click to compact older turns' : ''}`;
  return { usedTokens, maxTokens, pct, tone, label, title, exact, canCompact };
});

async function compactConversation() {
  const sid = chat.sessionId.value;
  if (!sid || compacting.value || chat.streaming.value) return;
  compacting.value = true;
  try {
    const res = await request<{
      compacted: boolean;
      tokens_after?: number;
      saved_tokens?: number;
      context_fill_pct?: number;
      message?: string;
    }>(
      `/api/v1/sessions/${encodeURIComponent(sid)}/compact?agent_id=${encodeURIComponent(activeAgentId.value)}`,
      { method: 'POST' },
    );
    if (res.compacted) {
      if (typeof res.tokens_after === 'number') {
        compactedTokensAfter.value = res.tokens_after;
      }
      const saved = res.saved_tokens ?? 0;
      ui.showToast(
        saved > 0
          ? `Compacted conversation · saved ~${formatCompactTokens(saved)} tok`
          : 'Conversation compacted',
        'success',
      );
    } else {
      ui.showToast(res.message || 'Conversation is already compact', 'info');
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    compacting.value = false;
  }
}

function removeQueued(id: number) {
  queuedMessages.value = queuedMessages.value.filter((q) => q.id !== id);
}

async function sendText(override?: string) {
  const base = (override ?? draft.value).trim();
  if (!base && attachments.value.length === 0) return;

  const attSuffix = attachments.value
    .map((f) => `[attached: ${f.filename} (${f.file_id})]`)
    .join(' ');
  const fullText = [base, attSuffix].filter(Boolean).join('\n');

  draft.value = '';
  attachments.value = [];
  void nextTick(() => autoResizeTextarea());

  if (chat.streaming.value) {
    queuedMessages.value.push({ id: nextQueueId++, text: fullText });
    return;
  }

  scrollToBottom();
  compactedTokensAfter.value = null;

  await chat.send(
    activeAgentId.value,
    fullText,
    () => {
      void loadSessions(activeAgentId.value);
    },
    {
      enableThinking: thinkingMeta.value.enableThinking,
      enableSubagentThinking: thinkingMeta.value.enableSubagentThinking,
    },
  );
  scrollToBottom();
}

watch(
  () => chat.streaming.value,
  (isStreaming, wasStreaming) => {
    if (wasStreaming && !isStreaming && queuedMessages.value.length > 0) {
      const next = queuedMessages.value.shift();
      if (next) {
        void sendText(next.text);
      }
    }
  },
);

function onComposerKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Enter' && !ev.shiftKey) {
    ev.preventDefault();
    void sendText();
  }
}

async function uploadSingleFile(file: File) {
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('purpose', 'chat_attachment');
    const res = await request<{ file_id: string; filename: string }>('/api/v1/files', {
      method: 'POST',
      body: fd,
    });
    attachments.value.push(res);
    ui.showToast(`Attached ${res.filename}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    uploading.value = false;
  }
}

async function onFileInput(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  if (file) await uploadSingleFile(file);
  input.value = '';
}

async function onDropFile(ev: DragEvent) {
  draggingFile.value = false;
  const file = ev.dataTransfer?.files?.[0];
  if (file) await uploadSingleFile(file);
}

watch(
  () => chat.messages.value.length,
  () => scrollToBottom(),
);

watch(
  () => ws.events.value[0],
  (ev) => {
    if (ev?.type === 'mesh.message_routed' && chat.streaming.value) {
      const from = String(ev.data.from ?? '');
      const to = String(ev.data.to ?? '');
      const phase = String(ev.data.phase ?? 'sent');
      // Only show foreground Butler <-> Specialist delegations (ignore background memory/graph observers)
      const isBackgroundObserver =
        (from !== 'master' && to !== 'master') ||
        to === 'graph-minion' ||
        to === 'synthesis-minion' ||
        to === 'compaction-minion' ||
        to === 'briefing-minion' ||
        from === 'graph-minion' ||
        from === 'synthesis-minion' ||
        from === 'compaction-minion' ||
        from === 'briefing-minion';
      const targetId =
        !isBackgroundObserver && to && to !== 'master'
          ? to
          : !isBackgroundObserver && from && from !== 'master'
            ? from
            : '';
      if (targetId && activeAgentId.value === 'master') {
        const targetName = agents.value.find((a) => a.id === targetId)?.name ?? targetId;
        const isDone = phase === 'replied' || phase === 'completed' || phase === 'failed';
        chat.recordStep(
          `mesh:${targetId}`,
          isDone ? `Delegated to ${targetName}` : `Delegating to ${targetName}…`,
          isDone ? 'done' : 'running',
        );
      }
    } else if (ev?.type === 'helper.invoked' && chat.streaming.value) {
      const hid = String(ev.data.helper_id ?? 'helper');
      chat.recordStep(`helper:${hid}`, `Ran Helper · ${hid}`, 'done');
    } else if (ev?.type === 'bot.status_changed') {
      const id = String(ev.data.agent_id ?? '');
      const status = String(ev.data.status ?? 'online');
      agents.value = agents.value.map((a) => (a.id === id ? { ...a, status } : a));
    }
  },
);

function applyQueryPrompt(raw: unknown) {
  const qPrompt = typeof raw === 'string' ? raw.trim() : '';
  if (!qPrompt) return;
  draft.value = qPrompt;
  void nextTick(() => {
    autoResizeTextarea();
    textareaEl.value?.focus();
  });
  const nextQuery = { ...route.query };
  delete nextQuery.prompt;
  void router.replace({ query: nextQuery });
}

watch(
  () => route.query.prompt,
  (val) => applyQueryPrompt(val),
);

onMounted(async () => {
  window.addEventListener('mousedown', onDocClick);
  window.addEventListener('keydown', onDocKeydown);
  applyQueryPrompt(route.query.prompt);
  await Promise.all([loadAgents(), loadResidents()]);
  await loadSessions(activeAgentId.value);
});

onUnmounted(() => {
  window.removeEventListener('mousedown', onDocClick);
  window.removeEventListener('keydown', onDocKeydown);
});
</script>

<template>
  <div class="chat-shell" :class="{ 'history-open': historyOpen }">
    <!-- Collapsible Left Rail: Chat History (collapsed by default) -->
    <aside v-if="historyOpen" class="chat-rail">
      <BaseButton variant="primary" size="sm" class="new-chat-full" @click="startNewChat">
        <MessageSquarePlus :size="14" />
        <span>New Chat</span>
      </BaseButton>

      <div class="rail-heading">CHAT HISTORY</div>

      <select
        v-if="!auth.isChild && residents.length > 1"
        v-model="sessionFilterUserId"
        class="sess-filter"
        data-testid="chat-history-filter"
        @change="void loadSessions(activeAgentId)"
      >
        <option value="all">All People</option>
        <option value="mine">My Chats</option>
        <option v-for="r in residents" :key="r.id" :value="r.id">
          {{ r.display_name }}
        </option>
      </select>

      <div class="session-list">
        <div v-if="sessions.length === 0" class="empty-sess muted">No prior chats yet.</div>
        <button
          v-for="s in sessions"
          :key="s.id"
          type="button"
          class="sess-item"
          :class="{ active: s.id === chat.sessionId.value }"
          @click="openSession(s.id)"
        >
          <span class="sess-title">{{ s.title || s.id.slice(0, 14) }}</span>
          <span class="sess-time mono">
            <template v-if="!auth.isChild && residentNameFor(s.user_id)">{{ residentNameFor(s.user_id) }} · </template>{{ formatTime(s.updated_at) }}
          </span>
        </button>
      </div>
    </aside>

    <!-- Main Chat Pane -->
    <section
      class="chat-main"
      :class="{ 'drag-over': draggingFile }"
      @dragover.prevent="draggingFile = true"
      @dragleave.prevent="draggingFile = false"
      @drop.prevent="onDropFile"
    >
      <!-- Compact Conversation Header with History toggle & Agent Dropdown -->
      <header class="chat-header row-between">
        <div class="row" style="gap: 8px">
          <button
            type="button"
            class="icon-action"
            :class="{ active: historyOpen }"
            :title="historyOpen ? 'Hide chat history' : 'Show chat history'"
            aria-label="Toggle chat history"
            @click="historyOpen = !historyOpen"
          >
            <History :size="16" />
          </button>
          <button
            type="button"
            class="icon-action"
            title="New chat"
            aria-label="New chat"
            @click="startNewChat"
          >
            <MessageSquarePlus :size="16" />
          </button>
          <div ref="agentDropdownEl" class="agent-dd">
            <button
              type="button"
              class="agent-trigger"
              :class="{ open: agentMenuOpen }"
              aria-haspopup="listbox"
              :aria-expanded="agentMenuOpen"
              @click="agentMenuOpen = !agentMenuOpen"
            >
              <component
                :is="activeAgent ? agentIcon(activeAgent) : Cpu"
                :size="14"
                class="dd-ico"
              />
              <span class="dd-label">{{ activeAgent?.name ?? activeAgentId }}</span>
              <ChevronDown :size="13" class="dd-chev" :class="{ rotated: agentMenuOpen }" />
            </button>

            <div v-if="agentMenuOpen" class="agent-menu" role="listbox">
              <button
                v-for="a in sortedAgents"
                :key="a.id"
                type="button"
                role="option"
                :aria-selected="a.id === activeAgentId"
                class="agent-opt"
                :class="{ selected: a.id === activeAgentId }"
                @click="selectAgent(a.id)"
              >
                <component :is="agentIcon(a)" :size="14" class="dd-ico" />
                <span class="opt-main">
                  <span class="opt-name">{{ a.name }}</span>
                  <span class="opt-cat mono">{{ a.id === 'master' ? 'orchestrator' : a.category || a.role }}</span>
                </span>
                <span class="opt-dot" :class="`st-${a.status}`" :title="a.status" />
                <Check v-if="a.id === activeAgentId" :size="13" class="opt-check" />
              </button>
            </div>
          </div>
        </div>

        <div class="row chat-header-right" style="gap: 6px">
          <span class="model-pill mono" :title="activeAgent?.model_name || 'default-llm'">
            <Zap :size="10" style="color: var(--status-approval); flex-shrink: 0" />
            <span class="model-pill-text">{{ activeAgent?.model_name || 'default-llm' }}</span>
          </span>
          <BaseBadge
            class="chat-status-badge"
            :tone="
              activeAgent?.status === 'online'
                ? 'online'
                : activeAgent?.status === 'working'
                  ? 'working'
                  : 'offline'
            "
          >
            {{ activeAgent?.status ?? 'offline' }}
          </BaseBadge>
        </div>
      </header>

      <!-- Message Thread -->
      <div ref="messagesEl" class="thread" @scroll.passive="onThreadScroll">
        <div v-if="chat.loadingHistory.value" class="stack" style="max-width: 680px; margin: 0 auto">
          <div class="skeleton" style="height: 44px; width: 60%" />
          <div class="skeleton" style="height: 64px; width: 78%" />
        </div>

        <!-- Empty State + Starter Chips -->
        <ChatStarterPrompts
          v-else-if="chat.messages.value.length === 0"
          :title="activeAgent?.name ?? activeAgentId"
          :summary="activeAgent?.summary || 'Start a direct conversation over /api/v1 SSE.'"
          :icon="activeAgent ? agentIcon(activeAgent) : Cpu"
          :prompts="starterPrompts"
          :disabled="chat.streaming.value"
          @select="sendText"
        />

        <!-- Messages -->
        <div v-else class="thread-inner">
          <div
            v-for="m in chat.messages.value"
            :key="m.id"
            class="msg-row"
            :class="`role-${m.role}`"
          >
            <div class="msg-meta">
              <span>{{ m.role === 'user' ? 'You' : activeAgent?.name ?? activeAgentId }}</span>
              <span
                v-if="chat.streaming.value && m.id === chat.streamingMessageId.value"
                class="mono typing-label"
              >
                typing…<template v-if="m.tokens"> · {{ m.tokensPerSec }} tok/s</template>
              </span>
              <span v-else class="mono msg-telemetry">
                <span
                  v-if="m.role === 'assistant' && m.tokens"
                  class="tok-chip"
                >
                  {{ m.tokensPerSec }} tok/s
                  <span class="tok-popover" role="tooltip">
                    <span v-if="m.ttftSec !== undefined" class="tok-pop-row">
                      <span class="tok-pop-k">TTFT</span>
                      <span class="tok-pop-v">{{ m.ttftSec }}s</span>
                    </span>
                    <span v-if="m.promptTokens" class="tok-pop-row">
                      <span class="tok-pop-k">Input</span>
                      <span class="tok-pop-v">{{ m.promptTokens.toLocaleString() }} tok</span>
                    </span>
                    <span class="tok-pop-row">
                      <span class="tok-pop-k">Output</span>
                      <span class="tok-pop-v">{{ m.tokensExact ? '' : '~' }}{{ m.tokens.toLocaleString() }} tok</span>
                    </span>
                    <span class="tok-pop-row">
                      <span class="tok-pop-k">Speed</span>
                      <span class="tok-pop-v">{{ m.tokensPerSec }} tok/s</span>
                    </span>
                  </span>
                </span>
                <template v-if="m.role === 'assistant' && m.tokens"> · </template>
                {{ formatTime(m.ts) }}
              </span>
              <button
                v-if="m.content && !(chat.streaming.value && m.id === chat.streamingMessageId.value)"
                type="button"
                class="msg-copy-btn"
                :class="{ copied: copiedMsgId === m.id }"
                :title="copiedMsgId === m.id ? 'Copied!' : 'Copy message'"
                @click="copyMessage(m.id, m.content)"
              >
                <Check v-if="copiedMsgId === m.id" :size="12" />
                <Copy v-else :size="12" />
              </button>
            </div>
            <details v-if="m.role === 'assistant' && m.steps && m.steps.length > 0" class="timeline-pill mono">
              <summary>{{ m.steps.length }} tool / delegation {{ m.steps.length === 1 ? 'step' : 'steps' }}</summary>
              <ul class="timeline-list">
                <li v-for="st in m.steps" :key="st.id">
                  <span>{{ st.status === 'done' ? '✓' : '⋯' }}</span>
                  <span>{{ st.label }}</span>
                  <span v-if="st.durationSec !== undefined" class="muted">({{ st.durationSec }}s)</span>
                </li>
              </ul>
            </details>
            <div v-if="m.content && m.content.trim()" class="msg-bubble">
              <MarkdownViewer :content="cleanDisplayContent(m.role, m.content)" />
              <div
                v-if="extractApprovalId(m.role, m.content)"
                class="inline-approval-bar"
              >
                <template v-if="approvalStates[extractApprovalId(m.role, m.content)!] === 'approved'">
                  <BaseBadge tone="online">Approved</BaseBadge>
                </template>
                <template v-else-if="approvalStates[extractApprovalId(m.role, m.content)!] === 'denied'">
                  <BaseBadge tone="danger">Denied</BaseBadge>
                </template>
                <template v-else>
                  <BaseButton
                    variant="primary"
                    size="sm"
                    :loading="approvalStates[extractApprovalId(m.role, m.content)!] === 'busy'"
                    @click="decideInlineApproval(extractApprovalId(m.role, m.content)!, 'approve')"
                  >
                    Approve
                  </BaseButton>
                  <BaseButton
                    variant="danger"
                    size="sm"
                    :disabled="approvalStates[extractApprovalId(m.role, m.content)!] === 'busy'"
                    @click="decideInlineApproval(extractApprovalId(m.role, m.content)!, 'deny')"
                  >
                    Deny
                  </BaseButton>
                </template>
              </div>
            </div>
          </div>

          <!-- Animated Thinking Indicator (shown only before first token arrives) -->
          <div v-if="chat.streaming.value && !chat.streamingMessageId.value" class="msg-row role-assistant">
            <div class="msg-meta">
              <span>{{ activeAgent?.name ?? activeAgentId }}</span>
              <span class="mono">thinking…</span>
            </div>
            <div v-if="chat.activeSteps.value.length > 0" class="timeline-pill mono">
              <div v-for="st in chat.activeSteps.value" :key="st.id" class="timeline-live-row">
                <span>{{ st.status === 'done' ? '✓' : '⋯' }}</span>
                <span>{{ st.label }}</span>
                <span v-if="st.durationSec !== undefined" class="muted">({{ st.durationSec }}s)</span>
              </div>
            </div>
            <div class="msg-bubble typing-bubble">
              <span class="dot d1" />
              <span class="dot d2" />
              <span class="dot d3" />
            </div>
          </div>
        </div>

        <div v-if="chat.streamError.value" class="error-banner">
          {{ chat.streamError.value }}
        </div>
      </div>

      <!-- Floating Jump-to-Bottom Button -->
      <button
        v-if="showScrollDown && chat.messages.value.length > 0"
        type="button"
        class="scroll-bottom-btn"
        title="Jump to latest"
        aria-label="Jump to latest"
        @click="scrollToBottom()"
      >
        <ArrowDown :size="14" />
      </button>

      <!-- Docked Composer -->
      <form class="composer-wrap" @submit.prevent="sendText()">
        <div v-if="queuedMessages.length > 0" class="queue-strip">
          <div v-for="q in queuedMessages" :key="q.id" class="queue-item">
            <span class="queue-badge mono">Queued</span>
            <span class="queue-text">{{ q.text }}</span>
            <button type="button" class="att-rm" title="Remove queued message" @click="removeQueued(q.id)">
              ×
            </button>
          </div>
        </div>

        <div v-if="attachments.length > 0" class="att-row">
          <span v-for="att in attachments" :key="att.file_id" class="att-chip mono">
            {{ att.filename }}
            <button
              type="button"
              class="att-rm"
              @click="attachments = attachments.filter((a) => a.file_id !== att.file_id)"
            >
              ×
            </button>
          </span>
        </div>

        <div class="composer-box">
          <textarea
            ref="textareaEl"
            v-model="draft"
            rows="1"
            class="composer-textarea"
            :placeholder="
              chat.streaming.value
                ? `Queue a follow-up for ${activeAgent?.name ?? activeAgentId}…`
                : `Message ${activeAgent?.name ?? activeAgentId}…`
            "
            @input="autoResizeTextarea"
            @keydown="onComposerKeydown"
          />

          <div class="composer-toolbar">
            <div class="composer-tools-left">
              <label class="icon-action" title="Attach file (max 25 MB)">
                <input type="file" hidden :disabled="uploading" @change="onFileInput" />
                <Paperclip :size="15" />
              </label>

              <button
                type="button"
                class="think-pill"
                :class="{
                  active: thinkingMode !== 'fast',
                  deep: thinkingMode === 'deep',
                }"
                :aria-pressed="thinkingMode !== 'fast'"
                :title="thinkingMeta.title"
                @click="cycleThinkingMode"
              >
                <Brain :size="13" />
                <span>{{ thinkingMeta.label }}</span>
              </button>
            </div>

            <div class="composer-tools-right">
              <button
                type="button"
                class="ctx-pill mono"
                :class="[`ctx-${contextStats.tone}`, { clickable: contextStats.canCompact }]"
                :title="contextStats.title"
                :disabled="!contextStats.canCompact || compacting"
                aria-label="Compact conversation context"
                @click="compactConversation"
              >
                <svg class="ctx-ring" viewBox="0 0 18 18" width="14" height="14" aria-hidden="true">
                  <circle class="ctx-ring-bg" cx="9" cy="9" r="7" />
                  <circle
                    class="ctx-ring-fg"
                    cx="9"
                    cy="9"
                    r="7"
                    :stroke-dasharray="43.98"
                    :stroke-dashoffset="43.98 - (43.98 * contextStats.pct) / 100"
                  />
                </svg>
                <span>{{ contextStats.label }}</span>
                <Minimize2 v-if="contextStats.canCompact" :size="11" class="ctx-compact-ico" />
              </button>

              <BaseButton
                v-if="chat.streaming.value"
                type="button"
                variant="danger"
                size="sm"
                aria-label="Stop generation"
                title="Stop generation"
                @click="chat.stop()"
              >
                <Square :size="13" />
              </BaseButton>
              <BaseButton
                v-else
                type="submit"
                variant="primary"
                size="sm"
                aria-label="Send message"
                :disabled="!draft.trim() && attachments.length === 0"
              >
                <Send :size="14" />
              </BaseButton>
            </div>
          </div>
        </div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.chat-shell {
  position: relative;
  container-type: inline-size;
  display: grid;
  grid-template-columns: 1fr;
  gap: var(--space-2);
  height: 100%;
  min-height: 0;
}
.chat-shell.history-open {
  grid-template-columns: 204px 1fr;
}

.chat-rail {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  overflow: hidden;
}
.new-chat-full {
  width: 100%;
}
.rail-heading {
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--text-secondary);
}
.sess-filter {
  width: 100%;
  height: 28px;
  padding: 0 26px 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-canvas);
  color: var(--text-primary);
  font-size: 12px;
}
.agent-dd {
  position: relative;
}
.agent-trigger {
  height: 30px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: var(--text-sm);
  font-weight: 600;
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.agent-trigger:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
}
.agent-trigger.open {
  border-color: var(--accent-primary);
}
.dd-ico {
  color: var(--accent-primary);
  flex-shrink: 0;
}
.dd-label {
  white-space: nowrap;
}
.dd-chev {
  color: var(--text-secondary);
  transition: transform var(--transition-fast);
}
.dd-chev.rotated {
  transform: rotate(180deg);
}
.agent-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  min-width: 230px;
  padding: 4px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  box-shadow: var(--shadow-md);
  z-index: var(--z-drawer);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.agent-opt {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 7px 9px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-primary);
  cursor: pointer;
  text-align: left;
  transition: background var(--transition-fast);
}
.agent-opt:hover {
  background: var(--bg-elevated);
}
.agent-opt.selected {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
}
.opt-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.opt-name {
  font-size: var(--text-sm);
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.opt-cat {
  font-size: 10px;
  color: var(--text-secondary);
}
.opt-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-full);
  background: var(--status-offline);
  flex-shrink: 0;
}
.opt-dot.st-online {
  background: var(--status-online);
  box-shadow: 0 0 6px var(--status-online);
}
.opt-dot.st-working {
  background: var(--status-working);
}
.opt-check {
  color: var(--accent-primary);
  flex-shrink: 0;
}
.chat-header-right {
  min-width: 0;
  flex-shrink: 1;
}
.chat-status-badge {
  flex-shrink: 0;
}
.model-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 11px;
  color: var(--text-secondary);
  min-width: 0;
  max-width: 150px;
  white-space: nowrap;
}
.model-pill-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-list {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.empty-sess {
  font-size: var(--text-xs);
  padding: 4px 2px;
}
.sess-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  width: 100%;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  text-align: left;
}
.sess-item:hover {
  background: var(--bg-elevated);
  color: var(--text-primary);
}
.sess-item.active {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
  color: var(--text-primary);
}
.sess-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sess-time {
  font-size: 10px;
  flex-shrink: 0;
}

/* Main chat column */
.chat-main {
  position: relative;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: border-color var(--transition-fast);
}
.chat-main.drag-over {
  border-color: var(--accent-primary);
}

.chat-header {
  padding: 8px 12px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-surface);
}

.thread {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
}
.thread-inner {
  max-width: 780px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.msg-row {
  display: flex;
  flex-direction: column;
  gap: 3px;
  max-width: 88%;
}
.msg-row.role-user {
  align-self: flex-end;
  align-items: flex-end;
}
.msg-row.role-assistant {
  align-self: flex-start;
  align-items: flex-start;
}
.msg-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--text-secondary);
  padding: 0 4px;
}
.msg-bubble {
  padding: 8px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  width: fit-content;
  max-width: 100%;
}
.role-user .msg-bubble {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent-primary) 28%, transparent);
}

.typing-label {
  color: var(--accent-primary);
}

.timeline-pill {
  margin-bottom: 4px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 11px;
  color: var(--text-secondary);
}

.timeline-pill summary {
  cursor: pointer;
  user-select: none;
}

.timeline-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.timeline-list li,
.timeline-live-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.typing-bubble {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 12px 16px;
}
.dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background: var(--accent-primary);
  animation: bounce-dot 1.2s ease-in-out infinite;
}
.d2 { animation-delay: 0.2s; }
.d3 { animation-delay: 0.4s; }
@keyframes bounce-dot {
  0%, 80%, 100% { transform: scale(0.7); opacity: 0.4; }
  40% { transform: scale(1.15); opacity: 1; }
}

.error-banner {
  max-width: 780px;
  margin: var(--space-3) auto 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--status-danger);
  background: var(--bg-elevated);
  color: var(--status-danger);
  font-size: var(--text-xs);
}

/* Composer */
.composer-wrap {
  padding: 6px 12px 10px;
  background: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.att-row {
  max-width: 780px;
  width: 100%;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.att-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 11px;
}
.att-rm {
  background: none;
  border: none;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 0;
}
.composer-box {
  max-width: 780px;
  width: 100%;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 7px 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  transition: border-color var(--transition-fast);
}
.composer-box:hover {
  border-color: var(--border-strong);
}
.composer-box:focus-within {
  border-color: var(--border-strong);
  box-shadow: none;
}
.composer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.composer-tools-left,
.composer-tools-right {
  display: flex;
  align-items: center;
  gap: 6px;
}
.think-pill {
  height: 26px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast);
}
.think-pill:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
  color: var(--text-primary);
}
.think-pill.active {
  border-color: color-mix(in srgb, var(--accent-primary) 50%, transparent);
  color: var(--accent-primary);
  background: var(--accent-soft);
}
.think-pill.deep {
  border-color: color-mix(in srgb, var(--accent-primary) 75%, transparent);
  font-weight: 600;
}
.ctx-pill {
  height: 26px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  user-select: none;
  cursor: default;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast);
}
.ctx-pill.clickable {
  cursor: pointer;
}
.ctx-pill.clickable:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
  color: var(--text-primary);
}
.ctx-compact-ico {
  opacity: 0.7;
}
.ctx-ring {
  transform: rotate(-90deg);
  flex-shrink: 0;
}
.ctx-ring-bg {
  fill: none;
  stroke: var(--border-subtle);
  stroke-width: 2.2;
}
.ctx-ring-fg {
  fill: none;
  stroke: var(--accent-primary);
  stroke-width: 2.2;
  stroke-linecap: round;
  transition: stroke-dashoffset 240ms ease, stroke 200ms ease;
}
.ctx-pill.ctx-warn {
  color: var(--status-approval);
  border-color: color-mix(in srgb, var(--status-approval) 40%, var(--border-subtle));
}
.ctx-pill.ctx-warn .ctx-ring-fg {
  stroke: var(--status-approval);
}
.ctx-pill.ctx-high {
  color: var(--status-danger);
  border-color: color-mix(in srgb, var(--status-danger) 45%, var(--border-subtle));
}
.ctx-pill.ctx-high .ctx-ring-fg {
  stroke: var(--status-danger);
}
.scroll-bottom-btn {
  position: absolute;
  left: 50%;
  bottom: 100px;
  transform: translateX(-50%);
  width: 30px;
  height: 30px;
  border-radius: var(--radius-full);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  box-shadow: var(--shadow-md);
  cursor: pointer;
  display: inline-grid;
  place-items: center;
  z-index: 5;
}
.scroll-bottom-btn:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
}
.icon-action {
  width: 28px;
  height: 28px;
  padding: 0;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  cursor: pointer;
  display: inline-grid;
  place-items: center;
  flex-shrink: 0;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast);
}
.icon-action:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
  color: var(--text-primary);
}
.icon-action.active {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent-primary) 45%, transparent);
  color: var(--accent-primary);
}
.composer-textarea {
  width: 100%;
  border: none;
  background: transparent;
  resize: none;
  outline: none;
  padding: 5px 4px;
  min-height: 30px;
  max-height: 140px;
  font-size: var(--text-sm);
  color: var(--text-primary);
}
.composer-textarea:hover,
.composer-textarea:focus,
.composer-textarea:focus-visible {
  border: none;
  outline: none;
  box-shadow: none;
}

@container (max-width: 620px) {
  .chat-shell.history-open {
    grid-template-columns: 1fr;
  }
  .chat-rail {
    position: absolute;
    inset: 44px auto 0 0;
    width: 224px;
    z-index: 15;
    box-shadow: var(--shadow-md);
  }
}
.msg-copy-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  opacity: 0.55;
  transition: opacity var(--transition-fast), background var(--transition-fast), color var(--transition-fast);
}
.msg-row:hover .msg-copy-btn,
.msg-copy-btn:focus-visible,
.msg-copy-btn.copied {
  opacity: 1;
}
.msg-copy-btn:hover {
  background: var(--bg-hover);
  border-color: var(--border-subtle);
  color: var(--text-primary);
}
.msg-copy-btn.copied {
  color: var(--status-online);
}
.queue-strip {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 6px;
}
.queue-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  font-size: var(--text-xs);
}
.queue-badge {
  color: var(--accent-primary);
  font-weight: 600;
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  flex-shrink: 0;
}
.queue-text {
  flex: 1;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tok-chip {
  position: relative;
  cursor: help;
  border-bottom: 1px dotted var(--border-strong);
  transition: color var(--transition-fast);
}
.tok-chip:hover {
  color: var(--text-primary);
}
.tok-popover {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  min-width: 148px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 11px;
  box-shadow: var(--highlight-top), var(--shadow-md);
  display: flex;
  flex-direction: column;
  gap: 4px;
  opacity: 0;
  pointer-events: none;
  transform: translateY(-2px);
  transition: opacity var(--transition-fast), transform var(--transition-fast);
  z-index: var(--z-sticky);
}
.tok-chip:hover .tok-popover {
  opacity: 1;
  transform: translateY(0);
}
.tok-pop-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  white-space: nowrap;
}
.tok-pop-k {
  color: var(--text-secondary);
}
.tok-pop-v {
  color: var(--text-primary);
  font-weight: 600;
}
.inline-approval-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
}
</style>
