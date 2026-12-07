<script setup lang="ts">
import { computed } from 'vue';
import type { VillageAgent } from '@/composables/useVillageWs';

const props = defineProps<{
  agents: VillageAgent[];
  pendingAgentIds: Set<string>;
  activePacket?: { from: string; to: string; ts: number } | null;
}>();

const emit = defineEmits<{ (e: 'select', agent: VillageAgent): void }>();

const CX = 360;
const CY = 220;
const RADIUS = 155;

const master = computed(
  () =>
    props.agents.find((a) => a.id === 'master') ?? {
      id: 'master',
      name: 'Butler',
      role: 'master',
      status: 'online',
    },
);

const specialists = computed(() => {
  const list = props.agents.filter((a) => a.id !== 'master');
  return list.map((agent, idx) => {
    const angle = (2 * Math.PI * idx) / Math.max(list.length, 1) - Math.PI / 2;
    return {
      agent,
      x: Math.round(CX + RADIUS * Math.cos(angle)),
      y: Math.round(CY + RADIUS * Math.sin(angle)),
    };
  });
});

function toneColor(status: string): string {
  if (status === 'online') return 'var(--status-online)';
  if (status === 'working') return 'var(--status-working)';
  if (status === 'input_required') return 'var(--status-approval)';
  return 'var(--status-offline)';
}
</script>

<template>
  <svg
    class="village-svg"
    viewBox="0 0 720 440"
    role="img"
    aria-label="2D Star Topology Bot Village"
  >
    <!-- Star roads: strictly Butler <-> Specialist (never Bot-to-Bot) -->
    <g v-for="s in specialists" :key="`road-${s.agent.id}`">
      <line
        :x1="CX"
        :y1="CY"
        :x2="s.x"
        :y2="s.y"
        class="star-road"
        :class="{ active: activePacket?.to === s.agent.id || activePacket?.from === s.agent.id }"
      />
      <circle
        v-if="activePacket?.to === s.agent.id || activePacket?.from === s.agent.id"
        r="5"
        class="packet-dot"
      >
        <animateMotion :dur="'1.2s'" repeatCount="indefinite" :path="`M${CX},${CY} L${s.x},${s.y}`" />
      </circle>
    </g>

    <!-- Specialist Cottages -->
    <g
      v-for="s in specialists"
      :key="s.agent.id"
      class="cottage"
      :class="{ offline: s.agent.status === 'offline' }"
      :transform="`translate(${s.x}, ${s.y})`"
      tabindex="0"
      role="button"
      @click="emit('select', s.agent)"
      @keydown.enter="emit('select', s.agent)"
    >
      <circle r="34" class="cottage-ring" :stroke="toneColor(s.agent.status)" />
      <polygon points="-18,-6 0,-22 18,-6" class="cottage-roof" />
      <rect x="-14" y="-6" width="28" height="20" rx="3" class="cottage-body" />
      <circle cx="0" cy="4" r="4" :fill="toneColor(s.agent.status)" />

      <!-- HITL Amber ! badge -->
      <g v-if="pendingAgentIds.has(s.agent.id) || s.agent.status === 'input_required'" class="hitl-flag" transform="translate(22, -22)">
        <circle r="11" fill="var(--status-approval)" />
        <text x="0" y="4" text-anchor="middle" fill="#0E1116" font-size="13" font-weight="700">!</text>
      </g>

      <!-- Offline zzz badge -->
      <text v-if="s.agent.status === 'offline'" x="20" y="-18" class="zzz-label">zzz</text>

      <text x="0" y="50" text-anchor="middle" class="cottage-label">{{ s.agent.name }}</text>
    </g>

    <!-- Center Town Square: Butler (Master) -->
    <g
      class="cottage master-hub"
      :transform="`translate(${CX}, ${CY})`"
      tabindex="0"
      role="button"
      @click="emit('select', master)"
      @keydown.enter="emit('select', master)"
    >
      <circle r="44" class="master-ring" />
      <circle r="36" class="master-core" />
      <text x="0" y="4" text-anchor="middle" class="master-title">Butler</text>
      <text x="0" y="58" text-anchor="middle" class="cottage-label">Town Square (Master)</text>
    </g>
  </svg>
</template>

<style scoped>
.village-svg {
  width: 100%;
  max-height: 480px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.star-road {
  stroke: var(--border-subtle);
  stroke-width: 2;
  stroke-dasharray: 5 5;
}
.star-road.active {
  stroke: var(--status-working);
  stroke-width: 2.5;
  stroke-dasharray: none;
}
.packet-dot {
  fill: var(--status-working);
}
.cottage {
  cursor: pointer;
  transition: opacity var(--transition-base);
}
.cottage.offline {
  opacity: 0.45;
}
.cottage-ring {
  fill: var(--bg-elevated);
  stroke-width: 2.5;
}
.cottage-roof {
  fill: var(--accent-primary);
}
.cottage-body {
  fill: var(--bg-canvas);
  stroke: var(--border-subtle);
  stroke-width: 1.5;
}
.master-ring {
  fill: none;
  stroke: var(--accent-primary);
  stroke-width: 2;
  stroke-dasharray: 4 4;
}
.master-core {
  fill: var(--bg-elevated);
  stroke: var(--accent-primary);
  stroke-width: 2.5;
}
.master-title {
  fill: var(--text-primary);
  font-size: 13px;
  font-weight: 700;
}
.cottage-label {
  fill: var(--text-secondary);
  font-size: 11px;
  font-weight: 500;
}
.zzz-label {
  fill: var(--status-offline);
  font-size: 11px;
  font-weight: 600;
}
.hitl-flag {
  animation: bob 1.2s ease-in-out infinite;
}
@keyframes bob {
  0%, 100% { transform: translate(22px, -22px); }
  50% { transform: translate(22px, -27px); }
}
</style>
