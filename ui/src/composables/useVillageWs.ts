import { ref } from 'vue';
import { useApi } from './useApi';
import type { ApprovalItem } from '@/components/base/ApprovalCard.vue';
import type { SoulIntent, SoulTraits } from '@/village3d/types';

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
  soul?: SoulTraits;
}

export interface VillageEvent {
  v: number;
  event_id: number;
  type: string;
  ts: string;
  data: Record<string, unknown>;
}

export interface ActivePacket {
  packetId: string;
  correlationId: string;
  from: string;
  to: string;
  label?: string;
  direction?: 'outbound' | 'inbound';
  phase?: 'sent' | 'replied' | 'failed';
  ts: number;
  expiresAt: number;
}

const TERMINAL_FLIGHT_MS = 580;
const ORPHAN_SAFETY_TTL_MS = 30_000;
const PING_INTERVAL_MS = 20_000;
const PONG_TIMEOUT_MS = 8_000;

const connected = ref(false);
const reconnecting = ref(false);
const agents = ref<VillageAgent[]>([]);
const statusByAgentId = ref<Record<string, string>>({});
const pendingApprovals = ref<ApprovalItem[]>([]);
const events = ref<VillageEvent[]>([]);
// Keyed by packetId so concurrent delegations & rapid outbound/inbound packets never collide
const activePackets = ref<Record<string, ActivePacket>>({});
// Tracks active correlationIds per undirected routeKey so long-running edges stay lit
const inFlightRoutes = ref<Record<string, number>>({});
const lastHelperSpark = ref<{
  helperId: string;
  ok: boolean;
  durationMs: number;
  ts: number;
} | null>(null);
const lastErrorEvent = ref<{
  ts: number;
  source: string;
  summary: string;
} | null>(null);
let errorEventTimer: ReturnType<typeof setTimeout> | null = null;

function pushErrorEvent(source: string, summary: string) {
  lastErrorEvent.value = { ts: Date.now(), source, summary };
  if (errorEventTimer) clearTimeout(errorEventTimer);
  // Keep pulse active for 48s so the 3D fire truck completes dispatch & auto-extinguish cleanly
  errorEventTimer = setTimeout(() => {
    lastErrorEvent.value = null;
  }, 48_000);
}
const soulIntents = ref<Record<string, SoulIntent>>({});
const lastGraphPulseTs = ref(0);
const lastDriftTs = ref(0);
const lastSoulRefreshTs = ref(0);
const lastHelperTs = ref(0);
const unreadAttentionCount = ref(0);
const tickerItems = ref<Array<{ id: string; text: string; ts: number }>>([]);

function pushTicker(text: string) {
  const now = Date.now();
  tickerItems.value = [{ id: `${now}-${Math.random()}`, text, ts: now }, ...tickerItems.value].slice(0, 12);
}

let sparkTimer: ReturnType<typeof setTimeout> | null = null;
let lastEventId = 0;
let socket: WebSocket | null = null;
let connectInFlight: Promise<void> | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let pingTimer: ReturnType<typeof setInterval> | null = null;
let pongTimeoutTimer: ReturnType<typeof setTimeout> | null = null;
let sweepTimer: ReturnType<typeof setInterval> | null = null;
let reconnectDelayMs = 2000;
let stopped = false;
let lastCityClock: { phase: string; season: string } | null = null;

function sendCityClock(phase: string, season: string) {
  lastCityClock = { phase, season };
  if (socket && socket.readyState === WebSocket.OPEN) {
    try {
      socket.send(JSON.stringify({ type: 'city.clock', phase, season }));
    } catch {
      // Ignore transient socket send error
    }
  }
}

function routeKeyOf(a: string, b: string): string {
  return [a, b].sort().join('<->');
}

const packetExpiryTimers = new Map<string, ReturnType<typeof setTimeout>>();
const inFlightByCorrelation = new Map<string, { rk: string; expiresAt: number }>();

function syncInFlightRoutesFromMap(now = Date.now()) {
  const nextRoutes: Record<string, number> = {};
  for (const [cid, entry] of inFlightByCorrelation.entries()) {
    if (entry.expiresAt <= now) {
      inFlightByCorrelation.delete(cid);
      continue;
    }
    const prev = nextRoutes[entry.rk] ?? 0;
    if (entry.expiresAt > prev) nextRoutes[entry.rk] = entry.expiresAt;
  }
  inFlightRoutes.value = nextRoutes;
}

function clearTransientPacketState() {
  for (const t of packetExpiryTimers.values()) clearTimeout(t);
  packetExpiryTimers.clear();
  inFlightByCorrelation.clear();
  activePackets.value = {};
  inFlightRoutes.value = {};
}

function removePacket(packetId: string) {
  const timer = packetExpiryTimers.get(packetId);
  if (timer) {
    clearTimeout(timer);
    packetExpiryTimers.delete(packetId);
  }
  if (!(packetId in activePackets.value)) return;
  const next = { ...activePackets.value };
  delete next[packetId];
  activePackets.value = next;
}

function clearPacketsByCorrelation(correlationId: string, phaseFilter?: 'sent') {
  let changed = false;
  const next: Record<string, ActivePacket> = {};
  for (const [k, pkt] of Object.entries(activePackets.value)) {
    const matchesCorr = pkt.correlationId === correlationId;
    const matchesPhase = !phaseFilter || pkt.phase === phaseFilter;
    if (matchesCorr && matchesPhase) {
      const timer = packetExpiryTimers.get(k);
      if (timer) {
        clearTimeout(timer);
        packetExpiryTimers.delete(k);
      }
      changed = true;
    } else {
      next[k] = pkt;
    }
  }
  if (changed) activePackets.value = next;
}

function schedulePacketExpiry(packetId: string, delayMs: number) {
  const prev = packetExpiryTimers.get(packetId);
  if (prev) clearTimeout(prev);
  packetExpiryTimers.set(
    packetId,
    setTimeout(() => removePacket(packetId), delayMs),
  );
}

function sweepExpiredPackets() {
  const now = Date.now();
  let changedPackets = false;
  const nextPackets: Record<string, ActivePacket> = {};
  for (const [k, pkt] of Object.entries(activePackets.value)) {
    if (pkt.expiresAt > now) {
      nextPackets[k] = pkt;
    } else {
      changedPackets = true;
    }
  }
  if (changedPackets) activePackets.value = nextPackets;

  let changedRoutes = false;
  for (const [cid, entry] of inFlightByCorrelation.entries()) {
    if (entry.expiresAt <= now) {
      inFlightByCorrelation.delete(cid);
      changedRoutes = true;
    }
  }
  if (changedRoutes) syncInFlightRoutesFromMap(now);
}

function isActivePendingApproval(a: ApprovalItem, nowMs = Date.now()): boolean {
  if (a.status && a.status !== 'pending') return false;
  if (a.expires_at) {
    const exp = Date.parse(a.expires_at);
    if (!Number.isNaN(exp) && exp <= nowMs) return false;
  }
  return true;
}

function sweepExpiredApprovals(nowMs = Date.now()) {
  if (pendingApprovals.value.length === 0) return;
  const active = pendingApprovals.value.filter((a) => isActivePendingApproval(a, nowMs));
  if (active.length !== pendingApprovals.value.length) {
    pendingApprovals.value = active;
  }
}

function syncPendingApprovals(items: ApprovalItem[]) {
  const nowMs = Date.now();
  pendingApprovals.value = items.filter((a) => isActivePendingApproval(a, nowMs));
}

function stopHeartbeat() {
  if (pingTimer) {
    clearInterval(pingTimer);
    pingTimer = null;
  }
  if (pongTimeoutTimer) {
    clearTimeout(pongTimeoutTimer);
    pongTimeoutTimer = null;
  }
}

function startHeartbeat() {
  stopHeartbeat();
  pingTimer = setInterval(() => {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    try {
      socket.send(JSON.stringify({ type: 'ping' }));
    } catch {
      return;
    }
    if (pongTimeoutTimer) clearTimeout(pongTimeoutTimer);
    pongTimeoutTimer = setTimeout(() => {
      // Half-open TCP/VPN socket detected; force clean reconnect
      socket?.close();
    }, PONG_TIMEOUT_MS);
  }, PING_INTERVAL_MS);
}

function scheduleReconnect(connectFn: () => Promise<void>) {
  if (stopped) return;
  reconnecting.value = true;
  const jitter = Math.round(Math.random() * 500);
  const wait = reconnectDelayMs + jitter;
  reconnectDelayMs = Math.min(reconnectDelayMs * 2, 30_000);
  if (reconnectTimer) clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(() => void connectFn(), wait);
}

export function useVillageWs() {
  const { request } = useApi();

  function ensureSweepTimer() {
    if (!sweepTimer) {
      sweepTimer = setInterval(() => {
        sweepExpiredPackets();
        sweepExpiredApprovals();
      }, 5000);
    }
  }

  ensureSweepTimer();

  async function connect() {
    stopped = false;
    ensureSweepTimer();
    if (socket && socket.readyState <= WebSocket.OPEN) return;
    if (connectInFlight) return connectInFlight;
    connectInFlight = (async () => {
    try {
      const { ticket } = await request<{ ticket: string }>('/api/v1/auth/ws-ticket', {
        method: 'POST',
      });
      if (stopped) return;
      if (socket && socket.readyState <= WebSocket.OPEN) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${proto}//${window.location.host}/api/v1/ws/village?ticket=${encodeURIComponent(ticket)}&since_event_id=${lastEventId}`;
      socket = new WebSocket(url);

      socket.onopen = () => {
        connected.value = true;
        reconnecting.value = false;
        reconnectDelayMs = 2000;
        clearTransientPacketState();
        startHeartbeat();
        if (lastCityClock) {
          sendCityClock(lastCityClock.phase, lastCityClock.season);
        }
      };

      socket.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as VillageEvent;
          if (msg.type === 'pong') {
            if (pongTimeoutTimer) {
              clearTimeout(pongTimeoutTimer);
              pongTimeoutTimer = null;
            }
            return;
          }
          if (typeof msg.event_id === 'number' && msg.event_id > lastEventId) {
            lastEventId = msg.event_id;
          }
          if (msg.type === 'village.snapshot') {
            const snapAgents = (msg.data.agents as VillageAgent[]) ?? [];
            agents.value = snapAgents;
            const nextStatus: Record<string, string> = {};
            for (const a of snapAgents) {
              if (a.id && a.status) nextStatus[a.id] = a.status;
            }
            statusByAgentId.value = nextStatus;
            const snapApprovals = (msg.data.pending_approvals as ApprovalItem[]) ?? [];
            syncPendingApprovals(snapApprovals);
            const snapIntents = (msg.data.soul_intents as Record<string, SoulIntent>) ?? {};
            if (Object.keys(snapIntents).length > 0) {
              const stamped: Record<string, SoulIntent> = {};
              const now = Date.now();
              for (const [k, v] of Object.entries(snapIntents)) {
                stamped[k] = { ...v, ts: v.ts ?? now };
              }
              soulIntents.value = stamped;
            }
          } else if (msg.type === 'agent.soul_intent') {
            const aid = String(msg.data.agent_id ?? '');
            if (aid) {
              const intentObj: SoulIntent = {
                agent_id: aid,
                mood: String(msg.data.mood ?? 'calm'),
                target_venue: String(msg.data.target_venue ?? 'bistro'),
                bubble: String(msg.data.bubble ?? ''),
                social_with: msg.data.social_with ? String(msg.data.social_with) : null,
                stay_sec: Number(msg.data.stay_sec ?? 45),
                trigger: msg.data.trigger ? String(msg.data.trigger) : undefined,
                ts: Date.now(),
              };
              soulIntents.value = { ...soulIntents.value, [aid]: intentObj };
              const agentName = agents.value.find((a) => a.id === aid)?.name ?? aid;
              const venueLabel = intentObj.target_venue.replace('_', ' ');
              const line = intentObj.bubble
                ? `${agentName} (${venueLabel}): "${intentObj.bubble}"`
                : `${agentName} headed to ${venueLabel}`;
              pushTicker(line);
            }
          } else if (msg.type === 'memory.graph_updated' || msg.type === 'memory.updated') {
            lastGraphPulseTs.value = Date.now();
            if (msg.type === 'memory.graph_updated') {
              pushTicker('Memory Vault updated the Knowledge Graph');
            }
          } else if (msg.type === 'attention.created') {
            const count = Number(msg.data.unread_count);
            if (Number.isFinite(count) && count >= 0) {
              unreadAttentionCount.value = count;
            } else {
              unreadAttentionCount.value += 1;
            }
            const title = String(msg.data.title ?? msg.data.summary ?? 'New Attention Hub item');
            pushTicker(`Attention: ${title}`);
          } else if (msg.type === 'agent.alert') {
            const summary = String(msg.data.summary ?? msg.data.message ?? msg.data.title ?? 'Agent alert');
            const src = String(msg.data.agent_id ?? msg.data.source_id ?? '').trim();
            pushTicker(src ? `Alert (${src}): ${summary}` : `Alert: ${summary}`);
            pushErrorEvent(src || 'agent', summary);
          } else if (msg.type === 'activity.appended') {
            const summary = String(msg.data.summary ?? '').trim();
            if (summary) pushTicker(summary);
          } else if (
            msg.type === 'mcp.drift_detected' ||
            msg.type === 'mcp.drift_unreachable' ||
            msg.type === 'mcp.drift_check'
          ) {
            lastDriftTs.value = Date.now();
            if (msg.type !== 'mcp.drift_check') {
              const summary = String(msg.data.summary ?? msg.type);
              pushTicker(summary);
            }
          } else if (msg.type === 'agent.soul_updated') {
            const aid = String(msg.data.agent_id ?? '');
            const traits = msg.data.soul as SoulTraits | undefined;
            if (aid && traits) {
              agents.value = agents.value.map((a) => (a.id === aid ? { ...a, soul: traits } : a));
            } else {
              lastSoulRefreshTs.value = Date.now();
            }
          } else if (msg.type === 'agent.renamed') {
            const aid = String(msg.data.agent_id ?? '');
            const newName = String(msg.data.name ?? '').trim();
            if (aid && newName) {
              agents.value = agents.value.map((a) => (a.id === aid ? { ...a, name: newName } : a));
            }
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
            const phase = String(msg.data.phase ?? (msg.data.active === false ? 'completed' : 'sent'));
            const rk = routeKeyOf(from, to);
            const now = Date.now();
            const corrId = String(msg.data.correlation_id ?? rk);

            if (phase === 'completed' || (msg.data.active === false && phase !== 'failed')) {
              // Call finished: stop outbound loop & in-flight route immediately; terminal reply finishes its own 580ms glide
              clearPacketsByCorrelation(corrId, 'sent');
              inFlightByCorrelation.delete(corrId);
              syncInFlightRoutesFromMap(now);
            } else if (phase === 'replied' || phase === 'failed') {
              // Terminal event: replace outbound loop with one crisp 580ms return glide
              clearPacketsByCorrelation(corrId, 'sent');
              inFlightByCorrelation.delete(corrId);
              syncInFlightRoutesFromMap(now);
              if (phase === 'failed') {
                pushErrorEvent(from || 'a2a', String(msg.data.summary ?? msg.data.label ?? 'Task failed'));
              }
              if (to) {
                const pktId = String(
                  msg.data.packet_id ?? `pkt_${now}_${Math.random().toString(36).slice(2, 6)}`,
                );
                activePackets.value = {
                  ...activePackets.value,
                  [pktId]: {
                    packetId: pktId,
                    correlationId: corrId,
                    from,
                    to,
                    label: msg.data.label
                      ? String(msg.data.label)
                      : msg.data.summary
                        ? String(msg.data.summary)
                        : phase === 'failed'
                          ? 'Failed'
                          : 'Reply',
                    direction: 'inbound',
                    phase,
                    ts: now,
                    expiresAt: now + TERMINAL_FLIGHT_MS,
                  },
                };
                schedulePacketExpiry(pktId, TERMINAL_FLIGHT_MS);
              }
            } else if (to) {
              // Outbound 'sent': continue animating until next event arrives (60s orphan safety cap only)
              const pktId = String(
                msg.data.packet_id ?? `pkt_${now}_${Math.random().toString(36).slice(2, 6)}`,
              );
              inFlightByCorrelation.set(corrId, { rk, expiresAt: now + ORPHAN_SAFETY_TTL_MS });
              syncInFlightRoutesFromMap(now);
              activePackets.value = {
                ...activePackets.value,
                [pktId]: {
                  packetId: pktId,
                  correlationId: corrId,
                  from,
                  to,
                  label: msg.data.label
                    ? String(msg.data.label)
                    : msg.data.summary
                      ? String(msg.data.summary)
                      : undefined,
                  direction: 'outbound',
                  phase: 'sent',
                  ts: now,
                  expiresAt: now + ORPHAN_SAFETY_TTL_MS,
                },
              };
              schedulePacketExpiry(pktId, ORPHAN_SAFETY_TTL_MS);
            }
          } else if (msg.type === 'approval.created') {
            const item = msg.data as unknown as ApprovalItem;
            if (item?.id && !pendingApprovals.value.some((a) => a.id === item.id)) {
              pendingApprovals.value = [item, ...pendingApprovals.value];
              pushTicker(`Approval requested: ${String(item.tool_name ?? item.id)}`);
            }
          } else if (msg.type === 'approval.resolved') {
            const id = String(msg.data.approval_id ?? '');
            pendingApprovals.value = pendingApprovals.value.filter((a) => a.id !== id);
          } else if (msg.type === 'helper.invoked') {
            lastHelperTs.value = Date.now();
            const helperId = String(msg.data.helper_id ?? '');
            lastHelperSpark.value = {
              helperId,
              ok: Boolean(msg.data.ok),
              durationMs: Number(msg.data.duration_ms ?? 0),
              ts: Date.now(),
            };
            if (helperId) {
              pushTicker(`Helper ${helperId} ${msg.data.ok ? 'ok' : 'failed'} (${Number(msg.data.duration_ms ?? 0)}ms)`);
            }
            if (!msg.data.ok) {
              pushErrorEvent(helperId || 'helper', `Helper ${helperId || 'task'} failed`);
            }
            if (sparkTimer) clearTimeout(sparkTimer);
            sparkTimer = setTimeout(() => {
              lastHelperSpark.value = null;
            }, 2500);
          }
          if (msg.type !== 'village.snapshot') {
            events.value = [msg, ...events.value].slice(0, 80);
          }
        } catch {
          // Ignore malformed frame
        }
      };

      socket.onclose = () => {
        connected.value = false;
        stopHeartbeat();
        clearTransientPacketState();
        scheduleReconnect(connect);
      };
    } catch {
      connected.value = false;
      stopHeartbeat();
      scheduleReconnect(connect);
    } finally {
      connectInFlight = null;
    }
    })();
    return connectInFlight;
  }

  function disconnect() {
    stopped = true;
    stopHeartbeat();
    clearTransientPacketState();
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (sweepTimer) {
      clearInterval(sweepTimer);
      sweepTimer = null;
    }
    if (sparkTimer) {
      clearTimeout(sparkTimer);
      sparkTimer = null;
    }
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
    inFlightRoutes,
    lastHelperSpark,
    lastErrorEvent,
    lastGraphPulseTs,
    lastDriftTs,
    lastSoulRefreshTs,
    lastHelperTs,
    unreadAttentionCount,
    soulIntents,
    tickerItems,
    connect,
    disconnect,
    syncPendingApprovals,
    sendCityClock,
  };
}
