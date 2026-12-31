<script setup lang="ts">
import { computed } from 'vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import type { HarvestRunStep, HarvestRunSummary } from '@/composables/useHarvest';

const props = defineProps<{
  open: boolean;
  run: HarvestRunSummary | null;
  steps: HarvestRunStep[];
  bundle: Record<string, unknown> | null;
}>();

const emit = defineEmits<{ (e: 'close'): void }>();

function safeParse(raw?: string | null): unknown {
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return raw;
  }
}

const maxDur = computed(() =>
  Math.max(1, ...props.steps.map((s) => Number(s.duration_ms ?? 0))),
);

const callSteps = computed(() =>
  props.steps.filter((s) =>
    ['call', 'paginate', 'enrich', 'minion_call'].includes(s.stage),
  ),
);

const conflictSteps = computed(() =>
  props.steps.filter((s) => s.status === 'conflict'),
);

const errorSteps = computed(() =>
  props.steps.filter((s) => s.status === 'error' || s.status === 'blocked'),
);

const minionStep = computed(() => props.steps.find((s) => s.stage === 'minion') ?? null);

const bundleClusters = computed(() => {
  const b = props.bundle as { clusters?: Array<Record<string, unknown>> } | null;
  return Array.isArray(b?.clusters) ? b.clusters : [];
});

const bundleDigests = computed(() => {
  const b = props.bundle as { digests?: Array<Record<string, unknown>> } | null;
  return Array.isArray(b?.digests) ? b.digests : [];
});

function formatLocal(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function statusTone(status: string): 'online' | 'working' | 'offline' | 'neutral' {
  if (status === 'ok' || status === 'cached') return 'online';
  if (status === 'running' || status === 'partial' || status === 'conflict') return 'working';
  if (status === 'error' || status === 'failed' || status === 'blocked') return 'offline';
  return 'neutral';
}
</script>

<template>
  <BaseDrawer
    :open="open"
    :title="run ? `Harvest Run ${run.run_id}` : 'Harvest Run Details'"
    width="640px"
    @close="emit('close')"
  >
    <div v-if="run" class="hrd-body stack">
      <!-- 1. Summary header -->
      <div class="hrd-summary">
        <BaseBadge :tone="statusTone(run.status)">{{ run.status }}</BaseBadge>
        <BaseBadge tone="neutral">{{ run.trigger }}</BaseBadge>
        <span class="muted">{{ formatLocal(run.started_at) }}</span>
        <span class="muted">{{ run.duration_ms ?? 0 }} ms</span>
        <span class="muted">
          +{{ run.added }} / ~{{ run.changed }} / -{{ run.removed }}
        </span>
        <span class="muted">
          Saved {{ run.entities_saved }}E / {{ run.facts_saved }}F
        </span>
      </div>

      <!-- 2. Stage Timeline / Waterfall -->
      <section class="hrd-section">
        <h3 class="hrd-heading">Timeline ({{ steps.length }} steps)</h3>
        <div class="hrd-timeline">
          <div
            v-for="s in steps"
            :key="s.seq"
            class="hrd-step-row"
            :style="{ paddingLeft: s.parent_seq ? '16px' : '0px' }"
          >
            <span class="hrd-seq">#{{ s.seq }}</span>
            <BaseBadge :tone="statusTone(s.status)">{{ s.stage }}</BaseBadge>
            <span class="hrd-tool">{{ s.tool_name || s.agent_id || '—' }}</span>
            <div class="hrd-bar-wrap">
              <div
                class="hrd-bar"
                :style="{ width: `${Math.max(4, Math.round(((s.duration_ms ?? 0) / maxDur) * 100))}%` }"
              />
            </div>
            <span class="hrd-dur">{{ s.duration_ms ?? 0 }}ms</span>
          </div>
        </div>
      </section>

      <!-- 3. Call Tree -->
      <section v-if="callSteps.length" class="hrd-section">
        <h3 class="hrd-heading">Nested Call Tree ({{ callSteps.length }})</h3>
        <div v-for="c in callSteps" :key="c.seq" class="hrd-card">
          <div class="row" style="justify-content: space-between; gap: 8px">
            <span class="hrd-mono">
              {{ c.parent_seq ? `↳ #${c.parent_seq} → ` : '' }}#{{ c.seq }} {{ c.agent_id }}.{{ c.tool_name }}
            </span>
            <BaseBadge :tone="statusTone(c.status)">{{ c.status }}</BaseBadge>
          </div>
          <pre v-if="c.args_json" class="hrd-pre">{{ c.args_json }}</pre>
          <p v-if="c.error" class="hrd-err">{{ c.error }}</p>
        </div>
      </section>

      <!-- 4. Cross-Integration Clusters & Digests -->
      <section v-if="bundleClusters.length || bundleDigests.length" class="hrd-section">
        <h3 class="hrd-heading">
          Merged Clusters ({{ bundleClusters.length }}) & Digests ({{ bundleDigests.length }})
        </h3>
        <div v-for="(cl, idx) in bundleClusters" :key="idx" class="hrd-card">
          <div class="row" style="gap: 6px; flex-wrap: wrap">
            <BaseBadge tone="neutral">{{ cl.cluster_id }}</BaseBadge>
            <span class="muted">
              Agents: {{ Array.isArray(cl.contributing_agents) ? cl.contributing_agents.join(', ') : '—' }}
            </span>
            <span v-if="Array.isArray(cl.matched_entity_ids) && cl.matched_entity_ids.length" class="muted">
              Matched: {{ cl.matched_entity_ids.join(', ') }}
            </span>
          </div>
          <pre class="hrd-pre">{{ JSON.stringify(cl.strong_keys ?? {}, null, 2) }}</pre>
        </div>
        <div v-for="(dg, idx) in bundleDigests" :key="`dg-${idx}`" class="hrd-card">
          <div class="row" style="gap: 6px">
            <BaseBadge tone="online">Digest</BaseBadge>
            <span class="hrd-mono">{{ dg.agent_id }} ({{ dg.digest_kind }})</span>
          </div>
          <pre class="hrd-pre">{{ JSON.stringify(dg.counts ?? {}, null, 2) }}</pre>
        </div>
      </section>

      <!-- 5. Minion / Memory-Agent / Graph-Minion -->
      <section class="hrd-section">
        <h3 class="hrd-heading">Memory Pipeline Outcomes</h3>
        <div class="hrd-card">
          <div><strong>memory-agent:</strong> {{ run.memory_decision || '—' }}</div>
          <div>
            <strong>graph-minion:</strong> {{ run.entities_saved }} entities, {{ run.facts_saved }} facts,
            {{ run.conflicts }} conflicts, {{ run.backlog_clusters }} backlog clusters
          </div>
          <pre v-if="minionStep?.sample_json" class="hrd-pre">{{ JSON.stringify(safeParse(minionStep.sample_json), null, 2) }}</pre>
        </div>
      </section>

      <!-- 6. Conflicts & Errors -->
      <section v-if="conflictSteps.length || errorSteps.length || run.error" class="hrd-section">
        <h3 class="hrd-heading">Conflicts & Errors</h3>
        <p v-if="run.error" class="hrd-err">{{ run.error }}</p>
        <div v-for="e in [...conflictSteps, ...errorSteps]" :key="`err-${e.seq}`" class="hrd-card">
          <BaseBadge :tone="statusTone(e.status)">{{ e.stage }} · {{ e.status }}</BaseBadge>
          <p class="hrd-err">{{ e.error || e.sample_json }}</p>
        </div>
      </section>
    </div>
  </BaseDrawer>
</template>

<style scoped>
.hrd-body {
  gap: 14px;
}
.hrd-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}
.hrd-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.hrd-heading {
  font-size: 12px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
  margin: 0;
}
.hrd-timeline {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hrd-step-row {
  display: grid;
  grid-template-columns: 36px 96px 1fr 90px 54px;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}
.hrd-seq,
.hrd-dur,
.hrd-mono {
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.hrd-tool {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hrd-bar-wrap {
  height: 6px;
  background: var(--border-subtle);
  border-radius: 3px;
  overflow: hidden;
}
.hrd-bar {
  height: 100%;
  background: var(--accent);
}
.hrd-card {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 8px 10px;
  font-size: 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hrd-pre {
  margin: 0;
  max-height: 140px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 11px;
  background: var(--bg-subtle);
  padding: 6px;
  border-radius: var(--radius-sm);
}
.hrd-err {
  margin: 0;
  color: var(--danger);
  font-size: 12px;
}
</style>
