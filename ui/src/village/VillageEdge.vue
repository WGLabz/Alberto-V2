<script setup lang="ts">
import { computed } from 'vue';
import { getSmoothStepPath, type EdgeProps } from '@vue-flow/core';
import { useVillageWs, type ActivePacket } from '@/composables/useVillageWs';

const props = defineProps<EdgeProps>();
const ws = useVillageWs();

const pathData = computed(() => {
  const [path] = getSmoothStepPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition,
    borderRadius: 16,
  });
  return path;
});

const routeKey = computed(() => [props.source, props.target].sort().join('<->'));

// Read directly from useVillageWs() for 1-frame (<16ms) instant reactivity without VueFlow edge churn
const packets = computed<ActivePacket[]>(() => {
  const live = Object.values(ws.activePackets.value).filter(
    (p) =>
      (p.from === props.source && p.to === props.target) ||
      (p.from === props.target && p.to === props.source),
  );
  if (live.length > 0) return live;
  return Array.isArray(props.data?.packets) ? (props.data.packets as ActivePacket[]) : [];
});
const isActive = computed(
  () =>
    packets.value.length > 0 ||
    Boolean(ws.inFlightRoutes.value[routeKey.value]) ||
    Boolean(props.data?.isActive),
);
const isOnline = computed(() => {
  const st = ws.statusByAgentId.value[props.target];
  if (st) return st === 'online' || st === 'working';
  return Boolean(props.data?.isOnline);
});
const isInboundDominant = computed(() => {
  if (packets.value.length > 0) {
    return packets.value[packets.value.length - 1].direction === 'inbound';
  }
  return props.data?.direction === 'inbound';
});

const strokeColor = computed(() => {
  if (packets.value.some((p) => p.phase === 'failed')) return 'var(--status-danger)';
  if (isActive.value) return 'var(--status-working)';
  if (isOnline.value) return 'var(--accent-primary)';
  return 'var(--border-subtle)';
});

function chipWidthFor(label?: string): number {
  const text = label || 'Routing…';
  return Math.min(180, Math.max(76, text.length * 6.2 + 28));
}

function packetStroke(pkt: ActivePacket): string {
  return pkt.phase === 'failed' ? 'var(--status-danger)' : 'var(--status-working)';
}
</script>

<template>
  <g class="village-edge">
    <!-- Outer glow track ONLY when actively routing -->
    <path
      v-if="isActive"
      :d="pathData"
      fill="none"
      :stroke="strokeColor"
      stroke-width="6"
      stroke-opacity="0.2"
    />

    <!-- Static calm line when idle; animated marching dashes ONLY when active -->
    <path
      :d="pathData"
      fill="none"
      :stroke="strokeColor"
      :stroke-width="isActive ? 2.5 : 1.5"
      :stroke-opacity="isActive ? 1 : isOnline ? 0.45 : 0.35"
      :stroke-dasharray="isActive ? '7 5' : isOnline ? undefined : '4 6'"
      :class="{
        'edge-flow edge-fast': isActive && !isInboundDominant,
        'edge-flow-rev edge-fast': isActive && isInboundDominant,
      }"
    />

    <!-- Concurrent message packets keyed by packetId so parallel calls never collide -->
    <g
      v-for="pkt in packets"
      :key="pkt.packetId"
      class="mail-packet"
      :class="pkt.direction === 'inbound' ? 'flow-in' : 'flow-out'"
      :style="{ offsetPath: `path('${pathData}')` }"
    >
      <rect
        :x="-chipWidthFor(pkt.label) / 2"
        y="-11"
        :width="chipWidthFor(pkt.label)"
        height="22"
        rx="5"
        fill="var(--bg-surface)"
        :stroke="packetStroke(pkt)"
        stroke-width="1.5"
      />
      <!-- Mini mail icon on left of chip -->
      <g :transform="`translate(${-chipWidthFor(pkt.label) / 2 + 12}, 0)`">
        <rect
          x="-5.5"
          y="-4"
          width="11"
          height="8"
          rx="1.5"
          fill="none"
          :stroke="packetStroke(pkt)"
          stroke-width="1.3"
        />
        <polyline
          points="-4.8,-3.2 0,0.6 4.8,-3.2"
          fill="none"
          :stroke="packetStroke(pkt)"
          stroke-width="1.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </g>
      <text
        :x="-chipWidthFor(pkt.label) / 2 + 23"
        y="3.5"
        fill="var(--text-primary)"
        font-size="10"
        font-family="var(--font-mono)"
        font-weight="600"
      >
        {{ pkt.label || 'Routing…' }}
      </text>
    </g>
  </g>
</template>

<style scoped>
.edge-flow {
  animation: dash-march 1.2s linear infinite;
}
.edge-flow-rev {
  animation: dash-march-rev 1.2s linear infinite;
}
.edge-fast {
  animation-duration: 0.45s;
}
.mail-packet {
  offset-rotate: 0deg;
}
/* 1 real message = 1 crisp single-pass glide; marching dashed edge + WORKING node show active processing */
.mail-packet.flow-out {
  animation: packet-out 0.65s ease-out 1 forwards;
}
.mail-packet.flow-in {
  animation: packet-in 0.55s ease-out 1 forwards;
}
@keyframes packet-out {
  0% { offset-distance: 0%; opacity: 0; }
  12% { opacity: 1; }
  88% { opacity: 1; }
  100% { offset-distance: 100%; opacity: 0; }
}
@keyframes packet-in {
  0% { offset-distance: 100%; opacity: 0; }
  12% { opacity: 1; }
  88% { opacity: 1; }
  100% { offset-distance: 0%; opacity: 0; }
}
@keyframes dash-march {
  to {
    stroke-dashoffset: -24;
  }
}
@keyframes dash-march-rev {
  to {
    stroke-dashoffset: 24;
  }
}
</style>
