<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div v-if="meta.key === 'threshold'" class="gate-panel" data-testid="gate-panel">
      <header class="gate-head">
        <div>
          <h3>门槛发布</h3>
          <p class="page-desc">
            最低置信度与前两名分差作为一组发布，生成一份门槛发布回执；重复提交同一组只沿用原回执。
          </p>
        </div>
        <button class="btn" data-testid="load-gate" type="button" @click="loadGate">刷新当前门槛</button>
      </header>
      <p v-if="effectiveGate" class="gate-current" data-testid="effective-gate">
        <span v-if="effectiveGate.回执编号">回执 {{ effectiveGate.回执编号 }}</span>
        <span v-else>尚未发布门槛回执（来源：{{ effectiveGate.来源 }}）</span>
        <span>最低置信度 {{ effectiveGate.最低置信度 }}</span>
        <span>前两名分差 {{ effectiveGate.前两名分差 }}</span>
        <span>生效版本 {{ effectiveGate.生效版本 || '—' }}</span>
      </p>
      <form class="gate-form" @submit.prevent="submitGate">
        <label>
          <span>最低置信度</span>
          <input v-model="gateValues.最低置信度" data-testid="gate-min" placeholder="0 到 1，留空沿用当前值" />
        </label>
        <label>
          <span>前两名分差</span>
          <input v-model="gateValues.前两名分差" data-testid="gate-margin" placeholder="0 到 1，留空沿用当前值" />
        </label>
        <label>
          <span>调整原因</span>
          <input v-model="gateValues.调整原因" data-testid="gate-reason" placeholder="本次调整原因" />
        </label>
        <button class="btn primary" data-testid="publish-gate" type="submit" :disabled="publishingGate">
          {{ publishingGate ? '发布中…' : '成组发布门槛' }}
        </button>
      </form>
      <p v-if="gateMessage" class="gate-message" data-testid="gate-message">{{ gateMessage }}</p>
    </div>

    <div v-if="meta.key === 'human_review' && ticket" class="ticket-panel" data-testid="ticket-panel">
      <header class="gate-head">
        <div>
          <h3>复核单 {{ ticket.复核单.登记编号 }} · {{ ticket.人工复核状态 }}</h3>
          <p class="page-desc">核对原受理时用的完整一组门槛，再决定继续处理或按新门槛重新判停。</p>
        </div>
        <button class="btn ghost" type="button" data-testid="close-ticket" @click="ticket = null">关闭</button>
      </header>
      <div class="ticket-grid">
        <p><b>关联咨询</b>：{{ ticket.关联咨询 || '—' }}</p>
        <p><b>关联预测</b>：{{ ticket.关联预测 || '—' }}</p>
        <p><b>原分流结果</b>：{{ ticket.复核单记录的门槛.分流结果 }}</p>
        <p><b>判停分数</b>：{{ ticket.复核单记录的门槛.判停分数 ?? '—' }}</p>
        <p><b>备选分数</b>：{{ ticket.复核单记录的门槛.备选分数 ?? '—' }}</p>
        <p>
          <b>原门槛</b>：最低置信度 {{ ticket.复核单记录的门槛.最低置信度 }}，
          前两名分差 {{ ticket.复核单记录的门槛.前两名分差 }}
          <span v-if="ticket.复核单记录的门槛.门槛回执编号">
            （回执 {{ ticket.复核单记录的门槛.门槛回执编号 }}）
          </span>
        </p>
        <p>
          <b>当前生效门槛</b>：最低置信度 {{ ticket.当前生效门槛.最低置信度 }}，
          前两名分差 {{ ticket.当前生效门槛.前两名分差 }}
          <span v-if="ticket.当前生效门槛.回执编号">（回执 {{ ticket.当前生效门槛.回执编号 }}）</span>
        </p>
        <p v-if="ticket.重新判停" data-testid="rejudge">
          <b>按当前门槛重新判停</b>：{{ ticket.重新判停.分流结果 }}
          （回执 {{ ticket.重新判停.门槛回执 || '既有默认值' }}，
          最低置信度 {{ ticket.重新判停.完整一组.最低置信度 }}，
          分差 {{ ticket.重新判停.完整一组.前两名分差 }}）
        </p>
        <p v-else><b>按当前门槛重新判停</b>：缺少候选分数，无法重新判停</p>
      </div>
      <p class="page-desc">
        复核单固定保留原门槛与原分流。继续处理会按原回执接手；如已重新判停退出人工等待，
        请按流程提交复核结论。
      </p>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'human_review'"
              class="link"
              type="button"
              :data-testid="`ticket-${row.id}`"
              @click="openTicket(row.id)"
            >
              核对门槛
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadEffectiveGate,
  loadReviewTicket,
  moduleMeta,
  publishGate,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import type { GatePublishInput, GateSnapshot, ReviewTicket } from '@/api/backend-service'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const effectiveGate = ref<(GateSnapshot & { 来源: string }) | null>(null)
const gateValues = ref<GatePublishInput>({ 最低置信度: '', 前两名分差: '', 调整原因: '' })
const gateMessage = ref('')
const publishingGate = ref(false)
const ticket = ref<ReviewTicket | null>(null)

async function loadGate() {
  try {
    effectiveGate.value = await loadEffectiveGate()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '门槛读取失败'
  }
}

async function submitGate() {
  publishingGate.value = true
  errorMessage.value = ''
  gateMessage.value = ''
  try {
    const result = await publishGate(gateValues.value)
    gateMessage.value = result.message
    if (!result.ok) throw new Error(result.message)
    await loadGate()
    await reload()
  } catch (error) {
    gateMessage.value = error instanceof Error ? error.message : '门槛发布失败'
  } finally {
    publishingGate.value = false
  }
}

async function openTicket(id: number) {
  errorMessage.value = ''
  try {
    ticket.value = await loadReviewTicket(id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核单读取失败'
  }
}

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
    if (meta.key === 'human_review' && ticket.value && Number(ticket.value.复核单.id) === Number(row.id)) {
      await openTicket(Number(row.id))
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  if (meta.key === 'threshold') void loadGate()
})
</script>
