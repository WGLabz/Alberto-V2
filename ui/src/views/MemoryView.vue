<script setup lang="ts">
import { ref } from 'vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import MarkdownViewer from '@/components/base/MarkdownViewer.vue';
import { ApiError, useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface MemoryHit {
  id?: string;
  statement?: string;
  text?: string;
  source_tier?: number;
  score?: number;
  score_breakdown?: Record<string, number>;
  conflict?: boolean;
}

const { request } = useApi();
const ui = useUiStore();

const query = ref('');
const results = ref<MemoryHit[]>([]);
const searching = ref(false);

// Optimistic-locked Markdown note editor
const relPath = ref('global/profile.md');
const docTitle = ref('Owner Profile');
const docBody = ref('# Owner Profile\n\nWrite durable notes here...');
const ifMatchHash = ref<string | undefined>(undefined);
const conflictBanner = ref(false);
const savingDoc = ref(false);

async function runSearch() {
  if (!query.value.trim()) return;
  searching.value = true;
  try {
    const res = await request<{ items?: MemoryHit[]; results?: MemoryHit[] }>(
      `/api/v1/memory/search?q=${encodeURIComponent(query.value.trim())}`,
    );
    results.value = res.items ?? res.results ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    searching.value = false;
  }
}

async function loadDocument() {
  conflictBanner.value = false;
  try {
    const res = await request<{ title: string; body: string; content_hash?: string }>(
      `/api/v1/memory/documents/${encodeURIComponent(relPath.value)}`,
    );
    docTitle.value = res.title;
    docBody.value = res.body;
    ifMatchHash.value = res.content_hash;
    ui.showToast(`Loaded ${relPath.value}`, 'info');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function saveDocument() {
  savingDoc.value = true;
  conflictBanner.value = false;
  try {
    const res = await request<{ content_hash?: string }>('/api/v1/memory/documents', {
      method: 'PUT',
      body: JSON.stringify({
        rel_path: relPath.value,
        title: docTitle.value,
        body: docBody.value,
        if_match_hash: ifMatchHash.value,
      }),
    });
    ifMatchHash.value = res.content_hash;
    ui.showToast('Saved Markdown document', 'success');
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      conflictBanner.value = true;
    }
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingDoc.value = false;
  }
}
</script>

<template>
  <div class="stack">
    <div>
      <h2>Memory & Prompt Inspector</h2>
      <p class="muted">Bi-temporal memory search with provenance scoring and optimistic-locked Markdown editing.</p>
    </div>

    <div class="grid-2">
      <div class="stack">
        <BaseCard class="stack">
          <strong>Hybrid Memory Search</strong>
          <form class="row" @submit.prevent="runSearch">
            <BaseInput v-model="query" placeholder="Search facts, people, preferences..." style="flex: 1" />
            <BaseButton type="submit" variant="primary" :loading="searching">Search</BaseButton>
          </form>
        </BaseCard>

        <BaseCard v-if="results.length === 0">
          <p class="muted">Enter a query above to inspect Graph + Vector + Markdown memory hits.</p>
        </BaseCard>

        <BaseCard v-for="(hit, idx) in results" :key="hit.id ?? idx" class="stack">
          <div class="row-between">
            <BaseBadge :tone="hit.conflict ? 'approval' : 'online'">
              Tier {{ hit.source_tier ?? 2 }}
            </BaseBadge>
            <span v-if="hit.score !== undefined" class="mono muted">
              score {{ hit.score.toFixed(3) }}
            </span>
          </div>
          <p>{{ hit.statement || hit.text }}</p>
          <div v-if="hit.score_breakdown" class="mono muted" style="font-size: 11px">
            {{ JSON.stringify(hit.score_breakdown) }}
          </div>
        </BaseCard>
      </div>

      <BaseCard class="stack">
        <div class="row-between">
          <strong>Markdown Note Editor</strong>
          <span v-if="ifMatchHash" class="mono muted">hash: {{ ifMatchHash.slice(0, 8) }}</span>
        </div>
        <div class="row">
          <BaseInput v-model="relPath" label="Relative Path" monospace style="flex: 1" />
          <BaseButton size="sm" style="margin-top: 18px" @click="loadDocument">Load</BaseButton>
        </div>
        <BaseInput v-model="docTitle" label="Title" />
        <MarkdownViewer
          v-model:content="docBody"
          editable
          :if-match-hash="ifMatchHash"
          :conflict-banner="conflictBanner"
          @reload-disk="loadDocument"
        />
        <BaseButton variant="primary" size="sm" :loading="savingDoc" @click="saveDocument">
          Save Markdown (Optimistic Lock)
        </BaseButton>
      </BaseCard>
    </div>
  </div>
</template>
