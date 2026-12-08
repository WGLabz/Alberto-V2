<script setup lang="ts">
export type SpriteKind = 'master' | 'browser' | 'memory' | 'bot';

defineProps<{
  kind: SpriteKind;
  offline?: boolean;
  working?: boolean;
}>();
</script>

<template>
  <div class="sprite-stage" :class="[`sp-${kind}`, { sleeping: offline, working }]">
    <svg viewBox="0 0 44 44" class="sprite-svg" aria-hidden="true">
      <circle cx="22" cy="24" r="17" class="sprite-aura" />

      <!-- MASTER: Crowned Cyber-Butler -->
      <g v-if="kind === 'master'" class="sprite-bob">
        <polygon points="15,11 18,4 22,9 26,4 29,11" fill="var(--status-approval)" class="crown-gleam" />
        <rect x="11" y="11" width="22" height="19" rx="6" class="bot-shell master-shell" />
        <rect x="14" y="16" width="16" height="8" rx="3" fill="#0B0F17" />
        <g v-if="!offline" class="eye-blink">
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
      <g v-else-if="kind === 'browser'" class="sprite-bob">
        <line x1="22" y1="12" x2="22" y2="5" stroke="var(--status-working)" stroke-width="2" />
        <circle cx="22" cy="4.5" r="2.6" fill="var(--status-working)" class="antenna-pulse" />
        <rect x="11" y="12" width="22" height="20" rx="7" class="bot-shell" />
        <circle cx="17.5" cy="21" r="4.2" fill="#0B0F17" stroke="var(--status-working)" stroke-width="1.4" />
        <circle cx="26.5" cy="21" r="4.2" fill="#0B0F17" stroke="var(--status-working)" stroke-width="1.4" />
        <g v-if="!offline" class="eye-blink">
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
      <g v-else-if="kind === 'memory'" class="sprite-bob">
        <circle cx="9" cy="14" r="2.3" fill="var(--accent-primary)" class="orb-1" />
        <circle cx="35" cy="16" r="2.3" fill="var(--status-working)" class="orb-2" />
        <rect x="12" y="12" width="20" height="20" rx="9" class="bot-shell memory-shell" />
        <rect x="15" y="17" width="14" height="7" rx="3.5" fill="#0B0F17" />
        <g v-if="!offline" class="eye-blink">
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
        <g v-if="!offline" class="eye-blink">
          <circle cx="18.5" cy="20.5" r="1.9" fill="var(--status-online)" />
          <circle cx="25.5" cy="20.5" r="1.9" fill="var(--status-online)" />
        </g>
      </g>
    </svg>
  </div>
</template>

<style scoped>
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
.sprite-stage.working .sprite-bob {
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
</style>
