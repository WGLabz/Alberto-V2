import { ref } from 'vue';
import { useApi } from './useApi';

export interface ChatStep {
  id: string;
  label: string;
  status: 'running' | 'done';
  startedMs: number;
  durationSec?: number;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  ts: string;
  ttftSec?: number;
  tokens?: number;
  promptTokens?: number;
  tokensExact?: boolean;
  tokensPerSec?: number;
  steps?: ChatStep[];
}

export interface AgentSessionRow {
  id: string;
  user_id?: string;
  title: string;
  status: string;
  updated_at: string;
}

export function useChatStream() {
  const { request, authorizedFetch } = useApi();
  const messages = ref<ChatMessage[]>([]);
  const streaming = ref(false);
  const streamingMessageId = ref<string | null>(null);
  const activeSteps = ref<ChatStep[]>([]);
  const loadingHistory = ref(false);
  const currentTaskId = ref<string | null>(null);
  const sessionId = ref<string | null>(null);
  const streamError = ref<string | null>(null);
  let abortCtrl: AbortController | null = null;

  function resetSession() {
    abortCtrl?.abort();
    messages.value = [];
    sessionId.value = null;
    streamError.value = null;
    streaming.value = false;
    streamingMessageId.value = null;
    activeSteps.value = [];
    currentTaskId.value = null;
  }

  function recordStep(id: string, label: string, status: 'running' | 'done') {
    if (!streaming.value) return;
    const now = performance.now();
    const existing = activeSteps.value.find((s) => s.id === id);
    if (existing) {
      existing.label = label;
      existing.status = status;
      if (status === 'done') {
        existing.durationSec = Number(((now - existing.startedMs) / 1000).toFixed(1));
      }
      activeSteps.value = [...activeSteps.value];
    } else {
      activeSteps.value = [
        ...activeSteps.value,
        {
          id,
          label,
          status,
          startedMs: now,
          durationSec: status === 'done' ? 0.1 : undefined,
        },
      ];
    }
  }

  async function loadSession(agentId: string, targetSessionId: string) {
    abortCtrl?.abort();
    loadingHistory.value = true;
    streamError.value = null;
    sessionId.value = targetSessionId;
    try {
      const res = await request<{
        items?: Array<{ id: string; role: string; content: string; created_at?: string }>;
        messages?: Array<{ id: string; role: string; content: string; created_at?: string }>;
      }>(
        `/api/v1/sessions/${encodeURIComponent(targetSessionId)}/messages?agent_id=${encodeURIComponent(agentId)}&limit=100`,
      );
      const raw = res.items ?? res.messages ?? [];
      messages.value = raw.map((m) => ({
        id: m.id,
        role: m.role === 'user' ? 'user' : m.role === 'system' ? 'system' : 'assistant',
        content: m.content,
        ts: m.created_at ?? new Date().toISOString(),
      }));
    } catch (err) {
      streamError.value = (err as Error).message;
      messages.value = [];
    } finally {
      loadingHistory.value = false;
    }
  }

  async function send(
    agentId: string,
    text: string,
    onDone?: () => void,
    options?: { enableThinking?: boolean; enableSubagentThinking?: boolean },
  ) {
    const trimmed = text.trim();
    if (!trimmed || streaming.value) return;

    streamError.value = null;
    streaming.value = true;
    streamingMessageId.value = null;
    activeSteps.value = [];
    messages.value.push({
      id: `u_${Date.now()}`,
      role: 'user',
      content: trimmed,
      ts: new Date().toISOString(),
    });

    abortCtrl = new AbortController();
    try {
      const res = await authorizedFetch(`/api/v1/chat/${encodeURIComponent(agentId)}`, {
        method: 'POST',
        idempotent: true,
        body: JSON.stringify({
          message: trimmed,
          session_id: sessionId.value,
          enable_thinking: options?.enableThinking ?? true,
          enable_subagent_thinking: options?.enableSubagentThinking ?? false,
        }),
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
      let streamingMsgId: string | null = null;
      const sendStartMs = performance.now();
      let firstTokenMs = 0;

      const estimateTokens = (text: string, payload?: Record<string, unknown>): number => {
        const usage = payload?.usage as Record<string, unknown> | undefined;
        const explicit =
          Number(payload?.completion_tokens ?? payload?.tokens ?? usage?.completion_tokens ?? 0);
        if (Number.isFinite(explicit) && explicit > 0) return Math.round(explicit);
        return Math.max(1, Math.round(text.trim().length / 4));
      };

      const applyExactUsage = (target: ChatMessage, evPayload: Record<string, unknown>): void => {
        const usage = evPayload.usage as Record<string, unknown> | undefined;
        if (!usage) return;
        const completion = Number(usage.completion_tokens ?? 0);
        const prompt = Number(usage.prompt_tokens ?? 0);
        if (completion > 0) {
          target.tokens = Math.round(completion);
          target.tokensExact = true;
        }
        if (prompt > 0) target.promptTokens = Math.round(prompt);
        const tps = Number(usage.tokens_per_sec ?? 0);
        if (tps > 0) target.tokensPerSec = Number(tps.toFixed(1));
        const ttftMs = Number(usage.ttft_ms ?? 0);
        if (ttftMs > 0) target.ttftSec = Number((ttftMs / 1000).toFixed(2));
      };

      const computeTps = (tokens: number): number => {
        const refMs = firstTokenMs > 0 ? firstTokenMs : sendStartMs;
        const elapsedSec = Math.max(0.05, (performance.now() - refMs) / 1000);
        return Number((tokens / elapsedSec).toFixed(1));
      };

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
            } else if (eventType === 'delta') {
              const chunk = String(payload.delta ?? '');
              if (!chunk) continue;
              if (!streamingMsgId) {
                firstTokenMs = performance.now();
                const ttftSec = Number(((firstTokenMs - sendStartMs) / 1000).toFixed(2));
                streamingMsgId = String(payload.task_id ?? `a_${Date.now()}`);
                streamingMessageId.value = streamingMsgId;
                const tok = estimateTokens(chunk, payload);
                messages.value.push({
                  id: streamingMsgId,
                  role: 'assistant',
                  content: chunk,
                  ts: new Date().toISOString(),
                  ttftSec,
                  tokens: tok,
                  tokensPerSec: computeTps(tok),
                  steps: activeSteps.value.length > 0 ? [...activeSteps.value] : undefined,
                });
              } else {
                const target = messages.value.find((m) => m.id === streamingMsgId);
                if (target) {
                  target.content += chunk;
                  const tok = estimateTokens(target.content, payload);
                  target.tokens = tok;
                  target.tokensPerSec = computeTps(tok);
                  if (activeSteps.value.length > 0) target.steps = [...activeSteps.value];
                }
              }
            } else if (eventType === 'message') {
              const finalContent = String(payload.content ?? '');
              if (streamingMsgId) {
                const target = messages.value.find((m) => m.id === streamingMsgId);
                if (target && finalContent) {
                  target.content = finalContent;
                  const tok = estimateTokens(finalContent, payload);
                  target.tokens = tok;
                  target.tokensPerSec = computeTps(tok);
                  applyExactUsage(target, payload);
                  if (activeSteps.value.length > 0) target.steps = [...activeSteps.value];
                }
              } else {
                const tok = estimateTokens(finalContent, payload);
                const ttftSec = Number(((performance.now() - sendStartMs) / 1000).toFixed(2));
                messages.value.push({
                  id: String(payload.task_id ?? `a_${Date.now()}`),
                  role: 'assistant',
                  content: finalContent,
                  ts: new Date().toISOString(),
                  ttftSec,
                  tokens: tok,
                  tokensPerSec: computeTps(tok),
                  steps: activeSteps.value.length > 0 ? [...activeSteps.value] : undefined,
                });
              }
            } else if (eventType === 'done') {
              if (streamingMsgId) {
                const target = messages.value.find((m) => m.id === streamingMsgId);
                if (target) {
                  const explicitTok = estimateTokens(target.content, payload);
                  target.tokens = explicitTok;
                  target.tokensPerSec = computeTps(explicitTok);
                  applyExactUsage(target, payload);
                  if (activeSteps.value.length > 0) {
                    target.steps = activeSteps.value.map((s) => ({ ...s, status: 'done' as const }));
                  }
                }
              }
              onDone?.();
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
      streamingMessageId.value = null;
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

  return {
    messages,
    streaming,
    streamingMessageId,
    activeSteps,
    loadingHistory,
    currentTaskId,
    sessionId,
    streamError,
    resetSession,
    recordStep,
    loadSession,
    send,
    stop,
  };
}
