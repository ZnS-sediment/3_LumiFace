<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { number } from '../api/client'

interface FeatureCandidate {
  name: string
  template_map: string
  template_cosine: number
  closest_reference_cosine: number | null
  main_branch_score: number
  reference_weight: number
  main_branch_confirmed: boolean
}
interface FeatureFace {
  face_index: number
  dimensions: number
  columns: number
  rows: number
  vector_norm: number
  vector_signature: string
  source: string
  color_limit: number
  query_map: string
  candidate: FeatureCandidate | null
}
interface FeatureDisplay {
  network: string
  backbone: string
  detector: string
  runtime: string
  providers: string[]
  weights_fingerprint: string | null
  weight_source: string
  input_size: number[]
  faces: FeatureFace[]
}
const props = defineProps<{
  data: FeatureDisplay
  faces: { aligned_crop: string }[]
  reviewed: boolean
}>()
const selectedFace = ref(0)
watch(() => props.data, () => { selectedFace.value = 0 })
const current = computed(() => props.data.faces[selectedFace.value] || props.data.faces[0])
const crop = computed(() => props.faces[current.value?.face_index ?? 0]?.aligned_crop)
</script>

<template>
  <section id="deep-feature-panel" class="card deep-features" aria-labelledby="deep-feature-title">
    <div class="section-heading">
      <div>
        <span class="feature-eyebrow">本次识别 · 神经网络特征</span>
        <h2 id="deep-feature-title">深度学习特征提取</h2>
      </div>
      <span class="pill">{{ data.network }}</span>
    </div>
    <p class="feature-intro">
      五点关键点由检测网络预测，用于把人脸摆正；身份匹配使用识别网络自动提取的
      <strong>{{ current?.dimensions }} 维深度特征</strong>。
    </p>
    <ol class="feature-flow" aria-label="深度学习识别流程">
      <li><span>01</span><div><strong>自动检测人脸</strong><small>{{ data.detector }} 定位人脸与关键点</small></div></li>
      <li><span>02</span><div><strong>五点几何对齐</strong><small>校正为 {{ data.input_size.join(' × ') }} 人脸图像</small></div></li>
      <li class="feature-flow-active"><span>03</span><div><strong>神经网络提取特征</strong><small>图像 → {{ current?.dimensions }} 维身份表示</small></div></li>
      <li><span>04</span><div><strong>身份特征匹配</strong><small>与注册模板计算相似度</small></div></li>
    </ol>
    <div v-if="current" class="feature-content">
      <div class="feature-toolbar">
        <span>{{ current.source }}</span>
        <el-select v-if="data.faces.length > 1" v-model="selectedFace" aria-label="选择展示特征的人脸">
          <el-option v-for="(face, index) in data.faces" :key="face.face_index"
            :label="`第 ${face.face_index + 1} 张人脸`" :value="index" />
        </el-select>
      </div>
      <div class="feature-visuals">
        <div class="feature-input">
          <span class="feature-label">对齐人脸预览</span>
          <img v-if="crop" :src="crop" alt="深度特征对应的对齐人脸" width="112" height="112" />
          <dl>
            <div><dt>输出维度</dt><dd>{{ current.dimensions }}</dd></div>
            <div><dt>归一化长度</dt><dd>{{ number(current.vector_norm, 4) }}</dd></div>
          </dl>
        </div>
        <figure class="feature-map-card">
          <figcaption><strong>查询照片的深度特征</strong><small>{{ current.rows }} × {{ current.columns }} 特征网格</small></figcaption>
          <img :src="current.query_map" alt="本次查询的深度特征向量图" class="feature-map" />
          <p class="feature-map-note">{{ current.dimensions }} 个数值来自本次网络推理与特征处理</p>
        </figure>
        <figure class="feature-map-card">
          <figcaption><strong>候选身份的特征模板</strong><small>{{ current.candidate?.name || '暂无候选身份' }}</small></figcaption>
          <img v-if="current.candidate" :src="current.candidate.template_map"
            alt="主分支候选身份的深度特征模板图" class="feature-map" />
          <div v-else class="feature-map-empty">无可对照的身份模板，仍可查看查询特征</div>
          <p class="feature-map-note">由注册照片的深度特征建立，候选不代表确认结果</p>
        </figure>
      </div>
      <div class="feature-legend">
        <span>−{{ number(current.color_limit, 3) }}</span><i aria-hidden="true"></i>
        <span>+{{ number(current.color_limit, 3) }}</span>
        <p>每格对应特征向量的一维，颜色表示数值正负与大小。网格不是脸部位置或注意力图。</p>
      </div>
      <div v-if="current.candidate" class="feature-match-facts">
        <div><small>主分支第一候选</small><strong>{{ current.candidate.name }}</strong></div>
        <div><small>查询与平均模板的余弦相似度</small><strong>{{ number(current.candidate.template_cosine, 4) }}</strong></div>
        <div v-if="current.candidate.reference_weight > 0"><small>最近参考照片相似度</small><strong>{{ number(current.candidate.closest_reference_cosine, 4) }}</strong></div>
        <div><small>主分支匹配分数</small><strong>{{ number(current.candidate.main_branch_score, 4) }}</strong></div>
      </div>
      <p v-if="current.candidate?.reference_weight" class="feature-footnote">
        多参考评分：平均模板相似度 × {{ Math.round((1 - current.candidate.reference_weight) * 100) }}%
        ＋ 最近参考相似度 × {{ Math.round(current.candidate.reference_weight * 100) }}%。
      </p>
      <p v-if="reviewed" class="feature-review-note">
        此处展示全脸主分支特征；本次还使用了补充复核，最终判定与复核分数见上方识别结果。
      </p>
      <details class="feature-computation">
        <summary>查看本次特征计算信息</summary>
        <dl>
          <div><dt>识别网络</dt><dd>{{ data.network }} · {{ data.backbone }}</dd></div>
          <div><dt>推理环境</dt><dd>{{ data.runtime }} · {{ data.providers.join(' / ') || '未报告执行设备' }}</dd></div>
          <div><dt>模型权重摘要</dt><dd>{{ data.weights_fingerprint || '未报告' }}</dd></div>
          <div><dt>本次特征摘要</dt><dd>{{ current.vector_signature }}</dd></div>
        </dl>
        <p>使用预训练网络自动提取特征，注册时建立身份模板。此处展示主分支的量化可视化，不导出原始特征数组。</p>
      </details>
    </div>
  </section>
</template>

<style scoped>
.deep-features { margin-top: 20px; scroll-margin-top: 24px; }
.deep-features .section-heading { gap: 14px; flex-wrap: wrap; }
.feature-eyebrow { display: block; margin-bottom: 5px; color: #245baf; font-size: 12px; font-weight: 600; }
.feature-intro { margin: 14px 0 20px; color: #526071; font-size: 14px; }
.feature-intro strong { color: #245baf; }
.feature-flow { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); padding: 0; margin: 0 0 22px; list-style: none; border: 1px solid #dce1e7; border-radius: 6px; overflow: hidden; }
.feature-flow li { display: flex; align-items: center; gap: 10px; padding: 15px 12px; background: #f8fafc; min-width: 0; }
.feature-flow li + li { border-left: 1px solid #dce1e7; }
.feature-flow li > span { color: #6c7d91; font-size: 13px; }
.feature-flow strong { display: block; font-size: 13px; }
.feature-flow small { display: block; color: #526071; font-size: 11px; margin-top: 5px; line-height: 1.5; }
.feature-flow li.feature-flow-active { background: #edf3fc; }
.feature-flow-active strong, .feature-flow-active > span { color: #245baf; }
.feature-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; font-size: 13px; color: #526071; }
.feature-toolbar .el-select { width: 180px; flex-shrink: 0; }
.feature-visuals { display: grid; grid-template-columns: 156px minmax(0, 1fr) minmax(0, 1fr); gap: 18px; }
.feature-input { min-width: 0; }
.feature-label { display: block; font-size: 12px; color: #526071; margin-bottom: 12px; }
.feature-input img { display: block; border: 1px solid #dce1e7; border-radius: 5px; }
.feature-input dl { margin: 12px 0 0; font-size: 12px; }
.feature-input dl div { display: flex; justify-content: space-between; gap: 4px; margin: 7px 0; }
.feature-input dt { color: #526071; }
.feature-input dd { margin: 0; font-variant-numeric: tabular-nums; }
.feature-map-card { min-width: 0; margin: 0; padding: 14px; border: 1px solid #dce1e7; background: #fbfcfe; border-radius: 6px; }
.feature-map-card figcaption { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 5px; margin-bottom: 12px; }
.feature-map-card figcaption strong { font-size: 13px; font-weight: 600; }
.feature-map-card figcaption small { font-size: 11px; color: #526071; overflow-wrap: anywhere; }
.feature-map { display: block; width: 100%; aspect-ratio: 2; image-rendering: pixelated; border: 1px solid #e2e8f0; }
.feature-map-note { font-size: 11px; color: #526071; margin: 9px 0 0; }
.feature-map-empty { display: flex; align-items: center; justify-content: center; aspect-ratio: 2; font-size: 12px; color: #526071; border: 1px dashed #cbd2da; }
.feature-legend { display: flex; align-items: center; gap: 8px; margin: 12px 0 20px; font-size: 11px; color: #526071; flex-wrap: wrap; }
.feature-legend i { display: inline-block; width: 100px; height: 7px; border-radius: 4px; background: linear-gradient(to right, #d9843e, #f0f4f6, #246abe); }
.feature-legend p { margin: 0 0 0 8px; flex: 1; min-width: 180px; }
.feature-match-facts { display: flex; gap: 24px; flex-wrap: wrap; padding: 15px 18px; background: #f3f6fa; border-radius: 5px; }
.feature-match-facts small { display: block; color: #526071; font-size: 11px; margin-bottom: 7px; }
.feature-match-facts strong { display: block; font-size: 15px; font-weight: 600; overflow-wrap: anywhere; }
.feature-footnote, .feature-review-note { margin: 10px 0 0; color: #526071; font-size: 12px; }
.feature-review-note { color: #735024; }
.feature-computation { border-top: 1px solid #e5e7eb; margin-top: 20px; padding-top: 14px; color: #526071; font-size: 12px; }
.feature-computation summary { cursor: pointer; color: #245baf; }
.feature-computation dl { margin: 14px 0; }
.feature-computation dl div { display: grid; grid-template-columns: 100px minmax(0, 1fr); gap: 12px; margin: 8px 0; }
.feature-computation dd { margin: 0; overflow-wrap: anywhere; }
.feature-computation p { margin: 10px 0 0; }
@media (max-width: 1050px) {
  .feature-flow { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .feature-flow li:nth-child(3) { border-left: 0; }
  .feature-flow li:nth-child(n+3) { border-top: 1px solid #dce1e7; }
  .feature-visuals { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .feature-input { grid-column: 1 / -1; display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
  .feature-input .feature-label { width: 100%; margin-bottom: 0; }
  .feature-input dl { width: 140px; margin: 0; }
}
@media (max-width: 600px) {
  .feature-flow li { padding: 11px 8px; gap: 6px; align-items: flex-start; }
  .feature-flow strong { font-size: 12px; }
  .feature-toolbar { align-items: flex-start; flex-direction: column; }
  .feature-visuals { grid-template-columns: minmax(0, 1fr); }
  .feature-match-facts { gap: 18px; }
  .feature-computation dl div { grid-template-columns: 76px minmax(0, 1fr); gap: 6px; }
}
</style>
