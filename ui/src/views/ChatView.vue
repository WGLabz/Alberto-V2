<script setup lang="ts">
import { onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import MarkdownViewer from '@/components/base/MarkdownViewer.vue';
import { useApi } from '@/composables/useApi';
import { useChatStream } from '@/composables/useChatStream';
import { useUiStore } from '@/stores/ui';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

const route = useRoute();
const { request } = useApi();
const ui = useUiStore();
const chat = useChatStream();
const ws = useVillageWs();

const agents = ref<VillageAgent[]>([]);
const activeAgentId = ref<string>(String(route.query.agent ?? 'master'));
const draft = ref('');
const uploading = ref(false);

watch(
  () => ws.events.value[0],
  (ev) => {
    if (ev?.type === 'bot.status_changed') {
      const id = String(ev.data.agent_id ?? '');
      const status = String(ev.data.status ?? 'online');
      agents.value = agents.value.map((a) => (a.id === id ? { ...a, status } : a));
    }
  },
);

async function loadAgents() {
  try {
    const res = await request<{ items: VillageAgent[] }>('/api/v1/agents');
    agents.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function onSend() {
  const text = draft.value;
  if (!text.trim()) return;
  draft.value = '';
  await chat.send(activeAgentId.value, text);
}

async function onUpload(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  uploading.value = true;
  try {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('purpose', 'chat_attachment');
    const res = await request<{ file_id: string; filename: string }>('/api/v1/files', {
      method: 'POST',
      body: fd,
    });
    draft.value = `${draft.value} [attached: ${res.filename} (${res.file_id})]`.trim();
    ui.showToast(`Uploaded ${res.filename}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    uploading.value = false;
    input.value = '';
  }
}

onMounted(() => void loadAgents());
</script>

<template>
  <div class="chat-layout">
    <BaseCard class="agent-rail stack">
      <strong>Agents</strong>
      <button
        v-for="a in agents"
        :key="a.id"
        type="button"
        class="agent-btn row-between"
        :class="{ active: a.id === activeAgentId }"
        @click="activeAgentId = a.id"
      >
        <span>{{ a.name }}</span>
        <BaseBadge :tone="a.status === 'online' ? 'online' : 'offline'">{{ a.status }}</BaseBadge>
      </button>
    </BaseCard>

    <BaseCard class="chat-pane">
      <header class="row-between chat-head">
        <div>
          <strong>Chatting with {{ activeAgentId }}</strong>
          <span v-if="chat.sessionId.value" class="muted mono"> · {{ chat.sessionId.value }}</span>
        </div>
        <BaseButton v-if="chat.streaming.value" variant="danger" size="sm" @click="chat.stop()">
          Stop
        </BaseButton>
      </header>

      <div class="messages-list">
        <div v-if="chat.messages.value.length === 0" class="muted">
          Send a message to start an SSE session with {{ activeAgentId }}.
        </div>
        <div
          v-for="m in chat.messages.value"
          :key="m.id"
          class="bubble"
          :class="`role-${m.role}`"
        >
          <MarkdownViewer :content="m.content" />
        </div>
        <p v-if="chat.streamError.value" class="err-msg">{{ chat.streamError.value }}</p>
      </div>

      <form class="composer row" @submit.prevent="onSend">
        <label class="upload-lbl">
          <input type="file" hidden :disabled="uploading" @change="onUpload" />
          <span class="upload-pill">{{ uploading ? '...' : 'Attach' }}</span>
        </label>
        <input
          v-model="draft"
          class="composer-input"
          placeholder="Ask Butler or a specialist..."
          :disabled="chat.streaming.value"
        />
        <BaseButton type="submit" variant="primary" :loading="chat.streaming.value">Send</BaseButton>
      </form>
    </BaseCard>
  </div>
</template>

<style scoped>
.chat-layout {
  display: grid;
  grid-template-columns: 240px 1fr;
  gap: var(--space-3);
  height: calc(100vh - var(--topbar-height) - 32px);
}
.agent-rail {
  overflow: auto;
}
.agent-btn {
  width: 100%;
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  cursor: pointer;
  text-align: left;
}
.agent-btn.active {
  border-color: var(--accent-primary);
  background: var(--bg-elevated);
}
.chat-pane {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
}
.chat-head {
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}
.messages-list {
  flex: 1;
  overflow: auto;
  padding: var(--space-3) 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.bubble {
  max-width: 80%;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
}
.role-user {
  align-self: flex-end;
  background: var(--bg-elevated);
  border-color: var(--accent-primary);
}
.role-assistant {
  align-self: flex-start;
  background: var(--bg-canvas);
}
.composer {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.composer-input {
  flex: 1;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
}
.upload-pill {
  display: inline-block;
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  font-size: var(--text-xs);
  cursor: pointer;
}
.err-msg {
  color: var(--status-danger);
  font-size: var(--text-sm);
}
@media (max-width: 820px) {
  .chat-layout {
    grid-template-columns: 1fr;
  }
}
</style>
