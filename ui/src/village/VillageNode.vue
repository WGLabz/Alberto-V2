<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import { AlertTriangle, MessageSquare, Zap } from 'lucide-vue-next';
import VillageSprite, { type SpriteKind } from './VillageSprite.vue';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

const ws = useVillageWs();

const props = defineProps<{
  data: {
    agent: VillageAgent;
    isMaster: boolean;
    hasHitl: boolean;
    specialistCount?: number;
    onInspect: (agent: VillageAgent) => void;
    onChat: (agent: VillageAgent) => void;
  };
}>();

const liveStatus = computed(
  () => ws.statusByAgentId.value[props.data.agent.id] ?? props.data.agent.status,
);
const liveHasHitl = computed(
  () =>
    props.data.hasHitl ||
    liveStatus.value === 'input_required' ||
    ws.pendingApprovals.value.some((a) => a.agent_id === props.data.agent.id),
);

const statusClass = computed(() => {
  const st = liveStatus.value;
  if (st === 'online') return 'st-online';
  if (st === 'working') return 'st-working';
  if (st === 'input_required') return 'st-approval';
  return 'st-offline';
});

const spriteKind = computed<SpriteKind>(() => {
  if (props.data.isMaster) return 'master';
  const a = props.data.agent;
  if (a.id.includes('browser') || a.category === 'research') return 'browser';
  if (a.id.includes('memory') || a.category === 'memory') return 'memory';
  return 'bot';
});

const isMinion = computed(() => props.data.agent.category === 'minion');
const isSleeping = computed(() => liveStatus.value === 'sleeping');
const isOffline = computed(
  () => liveStatus.value === 'offline' || liveStatus.value === 'sleeping',
);

const emoteText = computed(() => {
  const st = liveStatus.value;
  if (liveHasHitl.value || st === 'input_required') return 'Need approval!';
  if (st === 'working') return isMinion.value ? '⚡ Extracting…' : '⚡ Casting…';
  if (st === 'offline' || st === 'sleeping') return '';
  if (isMinion.value) return 'Minion ready';
  if (spriteKind.value === 'master') return 'Command ready';
  if (spriteKind.value === 'browser') return 'Scanning web';
  if (spriteKind.value === 'memory') return 'Recall ready';
  return 'Standing by';
});

const shortModel = computed(() => {
  const m = props.data.agent.model_name;
  if (!m) return 'default-llm';
  return m.length > 16 ? `${m.slice(0, 14)}…` : m;
});
</script>

<template>
  <div
    class="v-node cottage"
    :class="[statusClass, { 'is-master': data.isMaster, 'is-minion': isMinion, 'has-hitl': liveHasHitl }]"
    role="button"
    tabindex="0"
    @click="data.onInspect(data.agent)"
    @keydown.enter="data.onInspect(data.agent)"
  >
    <!-- Star-topology & on-the-fly minion connection handles -->
    <Handle
      v-if="!data.isMaster"
      type="target"
      :position="Position.Top"
      class="v-handle"
    />
    <Handle
      v-if="!isMinion"
      type="source"
      :position="Position.Bottom"
      class="v-handle"
    />

    <!-- Floating RPG speech bubble -->
    <div v-if="emoteText && !liveHasHitl" class="emote-bubble mono">
      {{ emoteText }}
    </div>

    <!-- HITL bouncing quest exclamation -->
    <div v-if="liveHasHitl" class="hitl-flag" title="Approval Required">
      <AlertTriangle :size="11" />
      <span>! QUEST</span>
    </div>

    <!-- Floating sleeping Zzz bubbles when sleeping or offline -->
    <div v-if="isOffline" class="zzz-cloud" aria-hidden="true">
      <span class="z1">z</span>
      <span class="z2">z</span>
      <span class="z3">z</span>
    </div>

    <!-- Subtle scanline shimmer on working -->
    <div v-if="liveStatus === 'working'" class="overdrive-sheen" aria-hidden="true" />

    <div class="node-body">
      <div class="node-head">
        <!-- Animated 2D Game Sprite Avatar -->
        <VillageSprite
          :kind="spriteKind"
          :offline="isOffline"
          :working="liveStatus === 'working'"
        />

        <div class="title-col">
          <div class="node-title">{{ data.agent.name }}</div>
          <div class="tag-row">
            <span class="role-tag mono">
              {{ data.isMaster ? 'BOSS · LVL 9' : (data.agent.category || 'BOT').toUpperCase() }}
            </span>
            <span class="live-tag" :class="statusClass">
              <i class="beacon" />
              {{ isSleeping ? 'SLEEP' : liveStatus.toUpperCase() }}
            </span>
          </div>
          <!-- Segmented RPG Energy Bar -->
          <div class="hp-track" aria-hidden="true">
            <div class="hp-fill" :class="statusClass" />
          </div>
        </div>
      </div>

      <div class="node-metrics">
        <span class="metric-chip mono" :title="data.agent.model_name || 'Default model'">
          <Zap :size="10" class="zap-ico" />
          {{ shortModel }}
        </span>
        <span v-if="isMinion" class="minion-chip mono" title="Background Minion (no direct chat)">
          MINION
        </span>
        <button
          v-else
          type="button"
          class="chat-chip"
          title="Open 0-Hop Chat"
          @click.stop="data.onChat(data.agent)"
        >
          <MessageSquare :size="11" />
          <span>Chat</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.v-node {
  width: 214px;
  background: var(--bg-surface);
  border: 2px solid var(--border-subtle);
  border-radius: 14px;
  box-shadow: 0 5px 0 var(--border-subtle), var(--shadow-md);
  position: relative;
  cursor: grab;
  transition: transform 140ms ease, border-color 140ms ease, box-shadow 140ms ease, opacity 200ms ease;
  overflow: visible;
}
.v-node:hover {
  transform: translateY(-3px) scale(1.015);
  border-color: var(--accent-primary);
  box-shadow: 0 7px 0 var(--border-subtle), 0 0 22px rgba(79, 140, 255, 0.35);
}
.v-node:active {
  cursor: grabbing;
  transform: translateY(2px);
  box-shadow: 0 2px 0 var(--border-subtle);
}
.v-node.is-master {
  width: 234px;
  border-color: var(--accent-primary);
  box-shadow: 0 5px 0 rgba(79, 140, 255, 0.5), 0 0 28px rgba(79, 140, 255, 0.28);
}
.v-node.is-minion {
  width: 198px;
  border-style: dashed;
  border-color: var(--status-working);
}
.minion-chip {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.05em;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--status-working);
  color: var(--status-working);
}
.v-node.st-online:not(.is-master) {
  border-color: rgba(46, 160, 67, 0.65);
  box-shadow: 0 5px 0 rgba(46, 160, 67, 0.28), 0 0 16px rgba(46, 160, 67, 0.14);
}
.v-node.st-working {
  border-color: var(--status-working);
  box-shadow: 0 5px 0 rgba(56, 189, 248, 0.5), 0 0 26px rgba(56, 189, 248, 0.42);
}
.v-node.st-offline {
  opacity: 0.66;
}
.v-node.has-hitl {
  border-color: var(--status-approval);
  box-shadow: 0 5px 0 rgba(245, 158, 11, 0.5), 0 0 24px rgba(245, 158, 11, 0.35);
}

.emote-bubble {
  position: absolute;
  top: -22px;
  left: 12px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  font-size: 9.5px;
  font-weight: 600;
  pointer-events: none;
  white-space: nowrap;
  box-shadow: var(--shadow-sm);
  animation: emote-float 3.4s ease-in-out infinite;
}
.st-working .emote-bubble {
  border-color: var(--status-working);
  color: var(--status-working);
}
@keyframes emote-float {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-2.5px); }
}

.hitl-flag {
  position: absolute;
  top: -14px;
  right: 10px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--status-approval);
  color: #0e1116;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.04em;
  animation: quest-bounce 0.9s ease-in-out infinite;
}
@keyframes quest-bounce {
  0%, 100% { transform: translateY(0) scale(1); }
  50% { transform: translateY(-5px) scale(1.08); }
}

.zzz-cloud {
  position: absolute;
  top: -14px;
  right: 10px;
  font-family: var(--font-mono);
  font-weight: 700;
  color: var(--status-offline);
  font-size: 11px;
  display: flex;
  gap: 2px;
  pointer-events: none;
}
.zzz-cloud .z1 { animation: float-z 2.2s ease-in-out infinite; }
.zzz-cloud .z2 { animation: float-z 2.2s ease-in-out 0.4s infinite; font-size: 13px; }
.zzz-cloud .z3 { animation: float-z 2.2s ease-in-out 0.8s infinite; font-size: 9px; }
@keyframes float-z {
  0%, 100% { transform: translateY(0); opacity: 0.35; }
  50% { transform: translateY(-6px); opacity: 1; }
}

.overdrive-sheen {
  position: absolute;
  inset: 0;
  border-radius: 12px;
  background: linear-gradient(110deg, transparent 30%, rgba(56, 189, 248, 0.14) 50%, transparent 70%);
  background-size: 200% 100%;
  animation: sheen 1.6s linear infinite;
  pointer-events: none;
}
@keyframes sheen {
  from { background-position: 200% 0; }
  to { background-position: -200% 0; }
}

.node-body {
  padding: 9px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.node-head {
  display: flex;
  align-items: center;
  gap: 9px;
}

.title-col {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.node-title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tag-row {
  display: flex;
  align-items: center;
  gap: 5px;
}
.role-tag {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.05em;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-elevated);
  color: var(--text-secondary);
}
.is-master .role-tag {
  background: rgba(79, 140, 255, 0.2);
  color: var(--accent-primary);
}
.live-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 9px;
  font-weight: 800;
  color: var(--status-offline);
}
.live-tag.st-online { color: var(--status-online); }
.live-tag.st-working { color: var(--status-working); }
.live-tag.st-approval { color: var(--status-approval); }

.beacon {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background: currentColor;
  display: inline-block;
}
.st-online .beacon { box-shadow: 0 0 8px var(--status-online); }
.st-working .beacon { animation: pulse-dot 0.8s infinite; }
@keyframes pulse-dot {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.45); opacity: 0.4; }
}

/* Segmented RPG HP / Energy bar */
.hp-track {
  height: 4px;
  width: 100%;
  border-radius: var(--radius-full);
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  overflow: hidden;
}
.hp-fill {
  height: 100%;
  width: 18%;
  border-radius: var(--radius-full);
  background: var(--status-offline);
  transition: width 300ms ease, background 300ms ease;
}
.hp-fill.st-online {
  width: 100%;
  background: linear-gradient(90deg, var(--status-online), var(--status-working));
}
.hp-fill.st-working {
  width: 100%;
  background: linear-gradient(90deg, var(--accent-primary), var(--status-working), var(--accent-primary));
  background-size: 200% 100%;
  animation: sheen 1.1s linear infinite;
}
.hp-fill.st-approval {
  width: 65%;
  background: var(--status-approval);
}

.node-metrics {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 5px;
  border-top: 1px dashed var(--border-subtle);
}
.metric-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10px;
  color: var(--text-secondary);
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  padding: 2px 6px;
  max-width: 124px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.zap-ico {
  color: var(--status-approval);
  flex-shrink: 0;
}
.chat-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
  transition: background 120ms ease, border-color 120ms ease, color 120ms ease, transform 120ms ease;
}
.chat-chip:hover {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: #ffffff;
  transform: scale(1.04);
}
.v-handle {
  opacity: 0;
  pointer-events: none;
  width: 6px;
  height: 6px;
}
</style>
