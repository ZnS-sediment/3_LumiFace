<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { number, percent, sceneLabel } from '../api/client'

type Decision = {
  outcome: string
  predicted_name?: string
  similarity?: number
  initial_similarity?: number
  review_policy?: string
  review_threshold?: number
  primary_score?: number
  auxiliary_score?: number
  result_id?: number
}
type Sample = {
  item_index: number
  scene: string
  filename: string
  expected_name: string
  methods: Record<string, Decision>
}
type Stats = {
  method: string
  label: string
  source?: string
  threshold?: number
  known: number
  correct: number
  unknown: number
  false_accept: number
  confirmation_rate: number | null
  unknown_far: number | null
  mean_ms: number | null
}
const props = defineProps<{ images: Sample[]; methods: Stats[]; scene: string }>()
const emit = defineEmits<{ preview: [id: number] }>()
const failures: Record<string, string> = {
  no_face: '漏检',
  rejected: '拒识',
  wrong_identity: '认错人',
  false_accept: '误接受',
  multiple_faces: '多脸未匹配',
  unclassified: '原因未记录',
}
const titles: Record<string, string> = {
  ...failures,
  correct: '识别正确',
  unknown_rejected: '正确拒绝',
  unknown_no_face: '未检出 · 未误接受',
}
const sceneRows = computed(() =>
  props.images.filter((x) => props.scene === 'all' || x.scene === props.scene),
)
const filterMethod = ref('')
const filterType = ref('')
const page = ref(1)
const pageSize = 12
const filter = (method = '', type = '') => {
  filterMethod.value = method
  filterType.value = type
  page.value = 1
}
watch(
  () => props.scene,
  () => filter(),
)
function wrong(d?: Decision) {
  return d && d.outcome in failures
}
const stats = computed(() =>
  props.methods.map((m) => {
    const counts: Record<string, number> = {}
    for (const image of sceneRows.value) {
      const d = image.methods[m.method]
      if (wrong(d)) counts[d.outcome] = (counts[d.outcome] || 0) + 1
    }
    return { ...m, counts, errors: m.known - m.correct + m.false_accept }
  }),
)
const categories = computed(() =>
  Object.entries(failures).filter(
    ([key]) =>
      !['multiple_faces', 'unclassified'].includes(key) || stats.value.some((m) => m.counts[key]),
  ),
)
const pairs = computed(() =>
  stats.value
    .filter((m) => !m.source)
    .flatMap((main) =>
      stats.value
        .filter((m) => m.source)
        .map((base) => {
          let better = 0,
            worse = 0,
            both = 0
          for (const row of sceneRows.value) {
            const a = row.methods[main.method],
              b = row.methods[base.method]
            if (!a || !b) continue
            if (wrong(a) && wrong(b)) both++
            else if (wrong(b)) better++
            else if (wrong(a)) worse++
          }
          return { main, base, better, worse, both }
        }),
    ),
)
const visible = computed(() =>
  sceneRows.value.filter((row) =>
    props.methods.some((m) => {
      if (filterMethod.value && filterMethod.value !== m.method) return false
      const d = row.methods[m.method]
      return filterType.value ? d?.outcome === filterType.value : wrong(d)
    }),
  ),
)
const paged = computed(() =>
  visible.value.slice((page.value - 1) * pageSize, page.value * pageSize),
)
const active = computed(() => props.methods.find((m) => m.method === filterMethod.value))
function reason(d: Decision, threshold?: number) {
  const score = d.similarity
  if (d.outcome === 'no_face') return '未检测到人脸，未执行匹配'
  if (d.outcome === 'rejected')
    return score != null && threshold != null
      ? '相似度 ' + number(score, 4) + ' 低于阈值 ' + number(threshold, 4)
      : '未通过身份确认'
  if (d.outcome === 'unclassified') return '历史记录不足，无法区分错误类型'
  if (['unknown_rejected', 'unknown_no_face', 'multiple_faces'].includes(d.outcome)) return ''
  return (d.predicted_name || '未记录身份') + (score == null ? '' : ' · ' + number(score, 4))
}
function difference(a: number | null, b: number | null) {
  if (a == null || b == null) return '未评估'
  return (a > b ? '+' : '') + ((a - b) * 100).toFixed(1) + ' 个百分点'
}
</script>

<template>
  <section aria-label="公开方法对照" class="method-comparison">
    <p class="muted">
      错图 = 已知身份未正确确认 + 未知身份被误接受。点击数字，查看对应图片和每种方法的判定。
    </p>
    <div class="scroll">
      <table class="counts" aria-label="方法错误统计">
        <thead>
          <tr>
            <th>方法</th>
            <th>已知正确 / 总数</th>
            <th>正确识别率</th>
            <th>错图</th>
            <th v-for="[key, label] in categories" :key="key">{{ label }}</th>
            <th>未知误接受率</th>
            <th>平均耗时</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in stats" :key="m.method">
            <th>
              <a v-if="m.source" :href="m.source" target="_blank" rel="noopener noreferrer"
                >{{ m.label }} ↗</a
              >
              <template v-else>{{ m.label }}</template>
            </th>
            <td>{{ m.correct }} / {{ m.known }}</td>
            <td>{{ percent(m.confirmation_rate) }}</td>
            <td>
              <button
                v-if="m.errors"
                class="count"
                :class="{ chosen: filterMethod === m.method && !filterType }"
                :aria-label="m.label + ' 错图 ' + m.errors + ' 张'"
                @click="filter(m.method)"
              >
                {{ m.errors }} 张</button
              ><span v-else>0 张</span>
            </td>
            <td v-for="[key, label] in categories" :key="key">
              <button
                v-if="m.counts[key]"
                class="count"
                :class="{ chosen: filterMethod === m.method && filterType === key }"
                :aria-label="m.label + ' ' + label + ' ' + m.counts[key] + ' 张'"
                @click="filter(m.method, key)"
              >
                {{ m.counts[key] }}
              </button>
              <span v-else>{{ key === 'false_accept' && !m.unknown ? '—' : '0' }}</span>
            </td>
            <td>
              {{ percent(m.unknown_far)
              }}<small v-if="m.unknown">{{ m.false_accept }} / {{ m.unknown }}</small>
            </td>
            <td>{{ number(m.mean_ms) }} ms</td>
          </tr>
        </tbody>
      </table>
    </div>
    <template v-if="sceneRows.length">
      <div class="pairs">
        <div v-for="p in pairs" :key="p.main.method + p.base.method">
          <b>{{ p.main.label }}</b> 对比 {{ p.base.label }}：
          <strong>纠正 {{ p.better }} 张</strong>，新增错误 {{ p.worse }} 张，共同出错
          {{ p.both }} 张。
          <small
            >正确识别率 {{ difference(p.main.confirmation_rate, p.base.confirmation_rate) }} ·
            未知误接受率 {{ difference(p.main.unknown_far, p.base.unknown_far) }}</small
          >
        </div>
      </div>
      <div class="section-heading">
        <h3>错图对照 · {{ visible.length }} 张</h3>
        <el-button v-if="active" size="small" @click="filter()">查看全部错图</el-button>
      </div>
      <p class="muted" role="status">
        {{
          active
            ? active.label + ' · ' + (failures[filterType] || '全部错误')
            : '任一方法出错即列入；同一张图只列一次。'
        }}
      </p>
      <div v-if="visible.length" class="scroll">
        <table class="cases" aria-label="逐图错误对照">
          <thead>
            <tr>
              <th>图片 / 真实身份</th>
              <th v-for="m in methods" :key="m.method">{{ m.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in paged" :key="row.item_index">
              <th>
                <button
                  class="photo"
                  :title="row.filename"
                  @click="emit('preview', row.methods[methods[0].method].result_id!)"
                >
                  #{{ row.item_index + 1 }} · {{ row.filename?.split('/').pop() }}
                </button>
                <small>{{ sceneLabel(row.scene) }} · 真实：{{ row.expected_name }}</small>
              </th>
              <td v-for="m in methods" :key="m.method">
                <template v-if="row.methods[m.method]">
                  <b :class="wrong(row.methods[m.method]) ? 'bad' : 'good'">{{
                    titles[row.methods[m.method].outcome]
                  }}</b>
                  <small>{{ reason(row.methods[m.method], m.threshold) }}</small>
                  <small v-if="row.methods[m.method].initial_similarity != null">
                    {{ row.methods[m.method].review_policy === 'dual-light-consensus-v1' ? '双模型复核' : row.methods[m.method].review_policy?.includes('face-consensus') || row.methods[m.method].review_policy?.includes('original-feature') ? '遮挡复核' : '逆光复核' }} · 初次 {{ number(row.methods[m.method].initial_similarity, 4) }}
                    → 复核 {{ number(row.methods[m.method].similarity, 4) }}
                    <template v-if="row.methods[m.method].review_policy === 'dual-light-consensus-v1'">
                      （归一化分数判定值 {{ number(row.methods[m.method].review_threshold, 4) }}）
                    </template>
                  </small>
                </template>
                <span v-else>未记录</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="muted">没有符合条件的错图</p>
      <el-pagination
        v-if="visible.length > pageSize"
        v-model:current-page="page"
        :page-size="pageSize"
        :total="visible.length"
        :pager-count="5"
        layout="prev,pager,next"
      />
    </template>
    <p v-else class="muted">该场景没有测试图片</p>
  </section>
</template>

<style scoped>
.method-comparison {
  min-width: 0;
}
.scroll {
  max-width: 100%;
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
th,
td {
  padding: 11px 9px;
  text-align: left;
  border-bottom: 1px solid #dfe6eb;
  line-height: 1.5;
}
thead {
  background: #f1f4f7;
  color: #324558;
}
.counts td,
.counts thead th {
  white-space: nowrap;
  text-align: center;
}
.counts th:first-child {
  text-align: left;
  min-width: 155px;
}
.cases th,
.cases td {
  min-width: 165px;
  overflow-wrap: anywhere;
}
.cases th:first-child {
  width: 24%;
}
a,
.photo {
  color: #155f9b;
}
button {
  background: transparent;
  border: 0;
  cursor: pointer;
  padding: 0;
  font: inherit;
}
.photo {
  text-align: left;
  overflow-wrap: anywhere;
}
.photo:hover,
a:hover {
  text-decoration: underline;
}
.count {
  color: #9e361c;
  background: #fff0e9;
  padding: 3px 9px;
  border-radius: 4px;
  font-weight: 600;
}
.count:hover,
.count.chosen {
  color: white;
  background: #963910;
}
small {
  display: block;
  color: #546677;
  font-size: 13px;
  font-weight: 400;
  margin-top: 3px;
}
.pairs {
  display: grid;
  gap: 9px;
  margin: 16px 0 22px;
  font-size: 14px;
  border-left: 3px solid #5091ba;
  padding-left: 14px;
  line-height: 1.65;
}
.good,
.pairs strong {
  color: #076857;
}
.bad {
  color: #a4372c;
}
.el-pagination {
  margin: 12px 0;
  max-width: 100%;
  overflow-x: auto;
}
</style>
