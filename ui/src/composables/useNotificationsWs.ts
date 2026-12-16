import { ref } from 'vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

export interface PushNotificationFrame {
  seq: number;
  id: string;
  type: 'notification';
  kind: 'alarm' | 'reminder' | 'timer' | 'briefing' | 'approval' | 'alert' | 'system';
  severity: 'info' | 'warning' | 'urgent';
  title: string;
  body: string;
  details_html?: string;
  source_id: string;
  source_name: string;
  action_route: string;
  attention_id?: string | null;
  created_at: string;
}

const connected = ref(false);
const lastSeq = ref(0);
const latestNotification = ref<PushNotificationFrame | null>(null);
const unreadDelta = ref(0);

let socket: WebSocket | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let retryDelayMs = 1500;
let started = false;

function playSubtleChime() {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(1174.66, ctx.currentTime + 0.14);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.36);
  } catch {
    // Browser autoplay policy may block audio before user gesture
  }
}

export function useNotificationsWs() {
  const { request } = useApi();
  const auth = useAuthStore();
  const ui = useUiStore();

  function disconnect() {
    started = false;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (socket) {
      try {
        socket.close();
      } catch {
        // ignore
      }
      socket = null;
    }
    connected.value = false;
  }

  async function connect() {
    if (!auth.accessToken || socket) return;
    started = true;
    try {
      const { ticket } = await request<{ ticket: string }>('/api/v1/auth/ws-ticket', {
        method: 'POST',
      });
      if (!started) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const afterQuery = lastSeq.value > 0 ? `&after_id=${lastSeq.value}` : '';
      const url = `${proto}//${window.location.host}/api/v1/notifications/ws?ticket=${encodeURIComponent(ticket)}${afterQuery}`;
      const ws = new WebSocket(url);
      socket = ws;

      ws.onopen = () => {
        connected.value = true;
        retryDelayMs = 1500;
      };

      ws.onmessage = (ev) => {
        try {
          const data = JSON.parse(String(ev.data)) as Record<string, unknown>;
          if (data.type === 'connected' && typeof data.latest_seq === 'number') {
            if (lastSeq.value === 0) lastSeq.value = data.latest_seq;
            return;
          }
          if (data.type === 'ping') {
            ws.send(JSON.stringify({ type: 'pong' }));
            return;
          }
          if (data.type === 'notification') {
            const frame = data as unknown as PushNotificationFrame;
            if (frame.seq > lastSeq.value) lastSeq.value = frame.seq;
            latestNotification.value = frame;
            unreadDelta.value += 1;
            const tone =
              frame.severity === 'urgent'
                ? 'danger'
                : frame.severity === 'warning' || frame.kind === 'timer'
                  ? 'info'
                  : 'success';
            ui.showToast(`${frame.title}: ${frame.body}`, tone);
            if (
              frame.kind === 'alarm' ||
              frame.kind === 'timer' ||
              frame.kind === 'reminder' ||
              frame.severity === 'urgent'
            ) {
              playSubtleChime();
            }
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        if (socket === ws) socket = null;
        connected.value = false;
        if (started && auth.accessToken) {
          const delay = retryDelayMs;
          retryDelayMs = Math.min(retryDelayMs * 2, 15000);
          reconnectTimer = setTimeout(() => {
            reconnectTimer = null;
            void connect();
          }, delay);
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    } catch {
      if (started && auth.accessToken) {
        const delay = retryDelayMs;
        retryDelayMs = Math.min(retryDelayMs * 2, 15000);
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          void connect();
        }, delay);
      }
    }
  }

  return {
    connected,
    lastSeq,
    latestNotification,
    unreadDelta,
    connect,
    disconnect,
  };
}

