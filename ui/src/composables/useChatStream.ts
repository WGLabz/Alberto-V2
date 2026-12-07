import { ref } from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useApi } from './useApi';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  ts: string;
}

export function useChatStream() {
  const auth = useAuthStore();
  const { request } = useApi();
  const messages = ref<ChatMessage[]>([]);
  const streaming = ref(false);
  const currentTaskId = ref<string | null>(null);
  const sessionId = ref<string | null>(null);
  const streamError = ref<string | null>(null);
  let abortCtrl: AbortController | null = null;

  async function send(agentId: string, text: string) {
    const trimmed = text.trim();
    if (!trimmed || streaming.value) return;

    streamError.value = null;
    streaming.value = true;
    messages.value.push({
      id: `u_${Date.now()}`,
      role: 'user',
      content: trimmed,
      ts: new Date().toISOString(),
    });

    abortCtrl = new AbortController();
    try {
      const res = await fetch(`/api/v1/chat/${encodeURIComponent(agentId)}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(auth.accessToken ? { Authorization: `Bearer ${auth.accessToken}` } : {}),
        },
        body: JSON.stringify({ message: trimmed, session_id: sessionId.value }),
        signal: abortCtrl.signal,
      });

      if (!res.ok || !res.body) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail?.error?.message ?? `Chat failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let eventType = 'message';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (line.startsWith('event:')) {
            eventType = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            const payload = JSON.parse(line.slice(5).trim()) as Record<string, unknown>;
            if (eventType === 'task_started') {
              currentTaskId.value = String(payload.task_id ?? '');
              sessionId.value = String(payload.session_id ?? sessionId.value ?? '');
            } else if (eventType === 'message') {
              messages.value.push({
                id: String(payload.task_id ?? `a_${Date.now()}`),
                role: 'assistant',
                content: String(payload.content ?? ''),
                ts: new Date().toISOString(),
              });
            } else if (eventType === 'error') {
              streamError.value = String(payload.error ?? 'Stream error');
            }
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        streamError.value = (err as Error).message;
      }
    } finally {
      streaming.value = false;
      currentTaskId.value = null;
      abortCtrl = null;
    }
  }

  async function stop() {
    const taskId = currentTaskId.value;
    abortCtrl?.abort();
    if (taskId) {
      await request(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {
        method: 'POST',
      }).catch(() => undefined);
    }
  }

  return { messages, streaming, currentTaskId, sessionId, streamError, send, stop };
}
