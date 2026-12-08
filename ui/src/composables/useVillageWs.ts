import { ref } from 'vue';
import { useApi } from './useApi';
import type { ApprovalItem } from '@/components/base/ApprovalCard.vue';

export interface VillageAgent {
  id: string;
  name: string;
  role: string;
  category?: string;
  summary?: string;
  status: string;
  runtime_type?: string;
  llm_endpoint_id?: string;
  model_name?: string;
}

export interface VillageEvent {
  v: number;
  event_id: number;
  type: string;
  ts: string;
  data: Record<string, unknown>;
}

export interface ActivePacket {
  from: string;
  to: string;
  label?: string;
  direction?: 'outbound' | 'inbound';
  ts: number;
}

const connected = ref(false);
const reconnecting = ref(false);
const agents = ref<VillageAgent[]>([]);
const statusByAgentId = ref<Record<string, string>>({});
const pendingApprovals = ref<ApprovalItem[]>([]);
const events = ref<VillageEvent[]>([]);
const activePackets = ref<Record<string, ActivePacket>>({});
const lastHelperSpark = ref<{
  helperId: string;
  ok: boolean;
  durationMs: number;
  ts: number;
} | null>(null);
let sparkTimer: ReturnType<typeof setTimeout> | null = null;
let lastEventId = 0;
let socket: WebSocket | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectDelayMs = 2500;
let stopped = false;

export function useVillageWs() {
  const { request } = useApi();

  async function connect() {
    stopped = false;
    if (socket && socket.readyState <= WebSocket.OPEN) return;
    try {
      const { ticket } = await request<{ ticket: string }>('/api/v1/auth/ws-ticket', {
        method: 'POST',
      });
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/api/v1/ws/village?ticket=${encodeURIComponent(ticket)}&since_event_id=${lastEventId}`;
      socket = new WebSocket(url);

      socket.onopen = () => {
        connected.value = true;
        reconnecting.value = false;
        reconnectDelayMs = 2500;
      };

      socket.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as VillageEvent;
          if (typeof msg.event_id === 'number' && msg.event_id > lastEventId) {
            lastEventId = msg.event_id;
          }
          if (msg.type === 'village.snapshot') {
            const snapAgents = (msg.data.agents as VillageAgent[]) ?? [];
            agents.value = snapAgents;
            const nextStatus: Record<string, string> = { ...statusByAgentId.value };
            for (const a of snapAgents) {
              if (a.id && a.status) nextStatus[a.id] = a.status;
            }
            statusByAgentId.value = nextStatus;
            pendingApprovals.value = (msg.data.pending_approvals as ApprovalItem[]) ?? [];
          } else if (msg.type === 'bot.status_changed') {
            const id = String(msg.data.agent_id ?? '');
            const st = String(msg.data.status ?? 'online');
            if (id) {
              statusByAgentId.value = { ...statusByAgentId.value, [id]: st };
              agents.value = agents.value.map((a) => (a.id === id ? { ...a, status: st } : a));
            }
          } else if (msg.type === 'mesh.message_routed') {
            const from = String(msg.data.from ?? 'master');
            const to = String(msg.data.to ?? '');
            const routeKey = [from, to].sort().join('<->');
            if (msg.data.active === false) {
              const next = { ...activePackets.value };
              delete next[routeKey];
              activePackets.value = next;
            } else if (to) {
              activePackets.value = {
                ...activePackets.value,
                [routeKey]: {
                  from,
                  to,
                  label: msg.data.label ? String(msg.data.label) : undefined,
                  direction: msg.data.direction === 'inbound' ? 'inbound' : 'outbound',
                  ts: Date.now(),
                },
              };
            }
          } else if (msg.type === 'approval.resolved') {
            const id = String(msg.data.approval_id ?? '');
            pendingApprovals.value = pendingApprovals.value.filter((a) => a.id !== id);
          } else if (msg.type === 'helper.invoked') {
            lastHelperSpark.value = {
              helperId: String(msg.data.helper_id ?? ''),
              ok: Boolean(msg.data.ok),
              durationMs: Number(msg.data.duration_ms ?? 0),
              ts: Date.now(),
            };
            if (sparkTimer) clearTimeout(sparkTimer);
            sparkTimer = setTimeout(() => {
              lastHelperSpark.value = null;
            }, 2500);
          }
          if (msg.type !== 'pong' && msg.type !== 'village.snapshot') {
            events.value = [msg, ...events.value].slice(0, 80);
          }
        } catch {
          // Ignore malformed frame
        }
      };

      socket.onclose = () => {
        connected.value = false;
        if (!stopped) {
          reconnecting.value = true;
          const wait = reconnectDelayMs;
          reconnectDelayMs = Math.min(reconnectDelayMs * 2, 30000);
          reconnectTimer = setTimeout(() => void connect(), wait);
        }
      };
    } catch {
      connected.value = false;
      if (!stopped) {
        reconnecting.value = true;
        const wait = reconnectDelayMs;
        reconnectDelayMs = Math.min(reconnectDelayMs * 2, 30000);
        reconnectTimer = setTimeout(() => void connect(), wait);
      }
    }
  }

  function disconnect() {
    stopped = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    socket?.close();
    socket = null;
  }

  return {
    connected,
    reconnecting,
    agents,
    statusByAgentId,
    pendingApprovals,
    events,
    activePackets,
    lastHelperSpark,
    connect,
    disconnect,
  };
}
