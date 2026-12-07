<script setup lang="ts">
import { computed } from 'vue';
import { getSmoothStepPath, type EdgeProps } from '@vue-flow/core';

const props = defineProps<EdgeProps>();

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

const isActive = computed(() => Boolean(props.data?.isActive));
const isOnline = computed(() => Boolean(props.data?.isOnline));
const packetLabel = computed(() => String(props.data?.label || 'Routing…'));
const isInbound = computed(() => props.data?.direction === 'inbound');
const packetKey = computed(() => `${props.data?.packetTs ?? 0}-${props.data?.direction ?? 'out'}`);

const strokeColor = computed(() => {
  if (isActive.value) return 'var(--status-working)';
  if (isOnline.value) return 'var(--accent-primary)';
  return 'var(--border-subtle)';
});

const chipWidth = computed(() => Math.min(180, Math.max(76, packetLabel.value.length * 6.2 + 28)));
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
      :class="{ 'edge-flow edge-fast': isActive && !isInbound, 'edge-flow-rev edge-fast': isActive && isInbound }"
    />

    <!-- Single crisp message packet per real call (CSS offset-path starts cleanly at t=0 on mount) -->
    <g
      v-if="isActive"
      :key="packetKey"
      class="mail-packet"
      :class="isInbound ? 'flow-in' : 'flow-out'"
      :style="{ offsetPath: `path('${pathData}')` }"
    >
      <rect
        :x="-chipWidth / 2"
        y="-11"
        :width="chipWidth"
        height="22"
        rx="5"
        fill="var(--bg-surface)"
        :stroke="strokeColor"
        stroke-width="1.5"
      />
      <!-- Mini mail icon on left of chip -->
      <g :transform="`translate(${-chipWidth / 2 + 12}, 0)`">
        <rect
          x="-5.5"
          y="-4"
          width="11"
          height="8"
          rx="1.5"
          fill="none"
          :stroke="strokeColor"
          stroke-width="1.3"
        />
        <polyline
          points="-4.8,-3.2 0,0.6 4.8,-3.2"
          fill="none"
          :stroke="strokeColor"
          stroke-width="1.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </g>
      <text
        :x="-chipWidth / 2 + 23"
        y="3.5"
        fill="var(--text-primary)"
        font-size="10"
        font-family="var(--font-mono)"
        font-weight="600"
      >
        {{ packetLabel }}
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
.mail-packet.flow-out {
  animation: packet-out 1.25s ease-in-out 1 forwards;
}
.mail-packet.flow-in {
  animation: packet-in 1.15s ease-in-out 1 forwards;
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
