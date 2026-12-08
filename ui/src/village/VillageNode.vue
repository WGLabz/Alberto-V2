<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import { AlertTriangle, MessageSquare, Zap } from 'lucide-vue-next';
import type { VillageAgent } from '@/composables/useVillageWs';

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

const statusClass = computed(() => {
  const st = props.data.agent.status;
  if (st === 'online') return 'st-online';
  if (st === 'working') return 'st-working';
  if (st === 'input_required') return 'st-approval';
  return 'st-offline';
});

const spriteKind = computed<'master' | 'browser' | 'memory' | 'bot'>(() => {
  if (props.data.isMaster) return 'master';
  const a = props.data.agent;
  if (a.id.includes('browser') || a.category === 'research') return 'browser';
  if (a.id.includes('memory') || a.category === 'memory') return 'memory';
  return 'bot';
});

const isMinion = computed(() => props.data.agent.category === 'minion');
const isOffline = computed(
  () => props.data.agent.status === 'offline' || props.data.agent.status === 'sleeping',
);

const emoteText = computed(() => {
  const st = props.data.agent.status;
  if (props.data.hasHitl || st === 'input_required') return 'Need approval!';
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
    :class="[statusClass, { 'is-master': data.isMaster, 'is-minion': isMinion, 'has-hitl': data.hasHitl }]"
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
    <div v-if="emoteText && !data.hasHitl" class="emote-bubble mono">
      {{ emoteText }}
    </div>

    <!-- HITL bouncing quest exclamation -->
    <div v-if="data.hasHitl" class="hitl-flag" title="Approval Required">
      <AlertTriangle :size="11" />
      <span>! QUEST</span>
    </div>

    <!-- Floating sleeping Zzz bubbles when offline -->
    <div v-if="isOffline" class="zzz-cloud" aria-hidden="true">
      <span class="z1">z</span>
      <span class="z2">z</span>
      <span class="z3">z</span>
    </div>

    <!-- Subtle scanline shimmer on working -->
    <div v-if="data.agent.status === 'working'" class="overdrive-sheen" aria-hidden="true" />

    <div class="node-body">
      <div class="node-head">
        <!-- Animated 2D Game Sprite Avatar -->
        <div class="sprite-stage" :class="[`sp-${spriteKind}`, { sleeping: isOffline }]">
          <svg viewBox="0 0 44 44" class="sprite-svg" aria-hidden="true">
            <circle cx="22" cy="24" r="17" class="sprite-aura" />

            <!-- MASTER: Crowned Cyber-Butler -->
            <g v-if="spriteKind === 'master'" class="sprite-bob">
              <polygon points="15,11 18,4 22,9 26,4 29,11" fill="var(--status-approval)" class="crown-gleam" />
              <rect x="11" y="11" width="22" height="19" rx="6" class="bot-shell master-shell" />
              <rect x="14" y="16" width="16" height="8" rx="3" fill="#0B0F17" />
              <g v-if="!isOffline" class="eye-blink">
                <circle cx="18.5" cy="20" r="2.2" fill="var(--status-working)" />
                <circle cx="25.5" cy="20" r="2.2" fill="var(--status-working)" />
              </g>
              <g v-else stroke="var(--status-offline)" stroke-width="1.6" stroke-linecap="round">
                <line x1="16.5" y1="20" x2="20" y2="20" />
                <line x1="24" y1="20" x2="27.5" y2="20" />
              </g>
              <polygon points="17,32 22,34.5 17,37" fill="var(--accent-primary)" />
              <polygon points="27,32 22,34.5 27,37" fill="var(--accent-primary)" />
              <circle cx="22" cy="34.5" r="1.7" fill="var(--status-approval)" />
            </g>

            <!-- BROWSER: Cyber-Explorer Bot -->
            <g v-else-if="spriteKind === 'browser'" class="sprite-bob">
              <line x1="22" y1="12" x2="22" y2="5" stroke="var(--status-working)" stroke-width="2" />
              <circle cx="22" cy="4.5" r="2.6" fill="var(--status-working)" class="antenna-pulse" />
              <rect x="11" y="12" width="22" height="20" rx="7" class="bot-shell" />
              <circle cx="17.5" cy="21" r="4.2" fill="#0B0F17" stroke="var(--status-working)" stroke-width="1.4" />
              <circle cx="26.5" cy="21" r="4.2" fill="#0B0F17" stroke="var(--status-working)" stroke-width="1.4" />
              <g v-if="!isOffline" class="eye-blink">
                <circle cx="17.5" cy="21" r="1.8" fill="var(--status-online)" />
                <circle cx="26.5" cy="21" r="1.8" fill="var(--status-online)" />
              </g>
              <g v-else stroke="var(--status-offline)" stroke-width="1.5">
                <line x1="15.5" y1="21" x2="19.5" y2="21" />
                <line x1="24.5" y1="21" x2="28.5" y2="21" />
              </g>
              <path d="M18 28 Q22 30.8 26 28" fill="none" stroke="var(--status-working)" stroke-width="1.4" stroke-linecap="round" />
            </g>

            <!-- MEMORY: Orbiting Crystal Brain-Bot -->
            <g v-else-if="spriteKind === 'memory'" class="sprite-bob">
              <circle cx="9" cy="14" r="2.3" fill="var(--accent-primary)" class="orb-1" />
              <circle cx="35" cy="16" r="2.3" fill="var(--status-working)" class="orb-2" />
              <rect x="12" y="12" width="20" height="20" rx="9" class="bot-shell memory-shell" />
              <rect x="15" y="17" width="14" height="7" rx="3.5" fill="#0B0F17" />
              <g v-if="!isOffline" class="eye-blink">
                <rect x="17.5" y="19" width="3" height="3" rx="1" fill="var(--accent-primary)" />
                <rect x="23.5" y="19" width="3" height="3" rx="1" fill="var(--accent-primary)" />
              </g>
              <g v-else stroke="var(--status-offline)" stroke-width="1.5">
                <line x1="17" y1="20.5" x2="20.5" y2="20.5" />
                <line x1="23.5" y1="20.5" x2="27" y2="20.5" />
              </g>
              <circle cx="22" cy="28" r="1.8" fill="var(--status-online)" />
            </g>

            <!-- GENERIC SPECIALIST: Chibi Bot -->
            <g v-else class="sprite-bob">
              <line x1="22" y1="12" x2="22" y2="6" stroke="var(--accent-primary)" stroke-width="2" />
              <circle cx="22" cy="5.5" r="2.2" fill="var(--status-online)" class="antenna-pulse" />
              <rect x="11" y="12" width="22" height="20" rx="6" class="bot-shell" />
              <rect x="14" y="17" width="16" height="7" rx="3" fill="#0B0F17" />
              <g v-if="!isOffline" class="eye-blink">
                <circle cx="18.5" cy="20.5" r="1.9" fill="var(--status-online)" />
                <circle cx="25.5" cy="20.5" r="1.9" fill="var(--status-online)" />
              </g>
            </g>
          </svg>
        </div>

        <div class="title-col">
          <div class="node-title">{{ data.agent.name }}</div>
          <div class="tag-row">
            <span class="role-tag mono">
              {{ data.isMaster ? 'BOSS · LVL 9' : (data.agent.category || 'BOT').toUpperCase() }}
            </span>
            <span class="live-tag" :class="statusClass">
              <i class="beacon" />
              {{ isOffline ? 'SLEEP' : data.agent.status.toUpperCase() }}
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

.sprite-stage {
  width: 42px;
  height: 42px;
  border-radius: 11px;
  background: var(--bg-canvas);
  border: 1.5px solid var(--border-subtle);
  display: grid;
  place-items: center;
  flex-shrink: 0;
  overflow: hidden;
}
.sprite-svg {
  width: 40px;
  height: 40px;
}
.sprite-aura {
  fill: var(--accent-primary);
  opacity: 0.14;
}
.sp-browser .sprite-aura { fill: var(--status-working); }
.sp-memory .sprite-aura { fill: var(--status-online); }
.bot-shell {
  fill: var(--bg-elevated);
  stroke: var(--border-subtle);
  stroke-width: 1.5;
}
.master-shell { stroke: var(--accent-primary); }
.memory-shell { stroke: var(--status-online); }

.sprite-stage:not(.sleeping) .sprite-bob {
  animation: sprite-idle 2.2s ease-in-out infinite;
  transform-origin: center;
}
.st-working .sprite-bob {
  animation-duration: 0.65s !important;
}
@keyframes sprite-idle {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-2.8px); }
}

.antenna-pulse {
  animation: antenna-glow 1.5s ease-in-out infinite;
}
@keyframes antenna-glow {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}

.eye-blink {
  animation: blink 3.8s infinite;
  transform-origin: 22px 20px;
}
@keyframes blink {
  0%, 91%, 100% { transform: scaleY(1); }
  95% { transform: scaleY(0.1); }
}

.orb-1 { animation: orb-float 1.8s ease-in-out infinite; }
.orb-2 { animation: orb-float 1.8s ease-in-out 0.9s infinite; }
@keyframes orb-float {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-3.5px); }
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
