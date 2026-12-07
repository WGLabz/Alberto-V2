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

const strokeColor = computed(() => {
  if (isActive.value) return 'var(--status-working)';
  if (isOnline.value) return 'var(--accent-primary)';
  return 'var(--border-subtle)';
});

const dur = computed(() => (isActive.value ? '1.1s' : '3.4s'));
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
      :class="{ 'edge-flow edge-fast': isActive }"
    />

    <!-- Traveling glowing Mail Packet ONLY when Master is actively talking to Bot -->
    <g v-if="isActive" class="mail-packet">
      <animateMotion :dur="dur" repeatCount="indefinite" :path="pathData" />
      <!-- Glow halo behind envelope -->
      <circle r="11" :fill="strokeColor" opacity="0.22" />
      <!-- Cute pixel-crisp envelope badge -->
      <rect
        x="-8"
        y="-5.5"
        width="16"
        height="11"
        rx="2.5"
        fill="var(--bg-surface)"
        :stroke="strokeColor"
        stroke-width="1.6"
      />
      <polyline
        points="-7,-4.5 0,0.8 7,-4.5"
        fill="none"
        :stroke="strokeColor"
        stroke-width="1.4"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </g>
  </g>
</template>

<style scoped>
.edge-flow {
  animation: dash-march 1.2s linear infinite;
}
.edge-fast {
  animation-duration: 0.45s;
}
@keyframes dash-march {
  to {
    stroke-dashoffset: -24;
  }
}
</style>
