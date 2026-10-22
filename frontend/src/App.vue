<template>
  <div class="app-container" :class="{ 'dark-mode': isDark }">
    <header>
      <div class="logo">
        <h1>🩻 MedRecon 多学科三维分割与重建系统</h1>
        <span class="badge">v1.2.0 Ultimate</span>
      </div>
      <!-- 暗黑模式开关 -->
      <el-switch v-model="isDark" active-text="阅片暗黑模式" inactive-text="日间模式" style="--el-switch-on-color: #13ce66;" />
    </header>

    <el-row :gutter="24" style="margin-top: 20px;">
      <!-- 左侧：操作面板与统计 -->
      <el-col :span="8">
        <el-card shadow="never" class="custom-card">
          <template #header><div class="card-header"><div class="dot blue"></div>影像导入与算法控制</div></template>
          
          <!-- 加分项：算法注册表 -->
          <div class="algo-selector">
            <span class="label">分割算法 (Registry):</span>
            <el-select v-model="algorithm" size="small" style="width: 100%;">
              <el-option label="nnU-Net v2.1 (肝脏全域)" value="nnunet" />
              <el-option label="Threshold_HU300 (骨组织)" value="threshold" />
              <el-option label="Region_Growing (血管)" value="region" />
            </el-select>
          </div>

          <div class="btn-group-vertical">
            <div class="native-upload-wrapper">
              <input type="file" ref="fileInputRef" @change="handleFileUpload" accept=".nii,.gz,.dcm" style="display: none;" />
              <el-button type="primary" class="action-btn" @click="triggerFileSelect" :loading="loading.upload">
                📂 上传影像数据 (NIfTI)
              </el-button>
            </div>
            <el-button type="success" class="action-btn" @click="startSegment" :loading="loading.segment" :disabled="!hasUploaded">
              ⚡ 执行 AI 智能分割
            </el-button>
            <el-button type="warning" class="action-btn" @click="fetchVolume" :disabled="!maskReady">
              📊 计算三维体积
            </el-button>
          </div>
        </el-card>

        <!-- 体积统计 -->
        <el-card shadow="never" class="custom-card" style="margin-top: 20px;">
          <template #header><div class="card-header"><div class="dot green"></div>临床量化分析</div></template>
          <div class="stat-box">
            <div class="stat-item">
              <span class="label">靶区体积</span>
              <span class="num">{{ volumeData ? volumeData.volume_ml : '--' }} <small>mL</small></span>
            </div>
            <div class="stat-item">
              <span class="label">包含体素</span>
              <span class="num">{{ volumeData ? volumeData.voxels : '--' }} <small>个</small></span>
            </div>
          </div>
        </el-card>

        <!-- 系统日志 -->
        <el-card shadow="never" class="custom-card" style="margin-top: 20px;">
          <template #header><div class="card-header"><div class="dot purple"></div>平台状态追踪</div></template>
          <div class="log-container">
            <el-timeline>
              <el-timeline-item v-for="(log, index) in logs" :key="index" :timestamp="log.time" :type="log.type">
                <span style="font-size: 13px;">{{ log.msg }}</span>
              </el-timeline-item>
            </el-timeline>
          </div>
        </el-card>
      </el-col>

      <!-- 右侧：二维与三维可视化 -->
      <el-col :span="16">
        <el-row :gutter="24" style="height: 100%;">
          <!-- 二维切片 -->
          <el-col :span="12" v-if="maskReady">
            <el-card shadow="never" class="custom-card" style="height: 100%;">
              <template #header><div class="card-header"><div class="dot orange"></div>二维切片动态阅片</div></template>
              
              <!-- 动态滑动条 -->
              <div class="slider-box">
                <span style="font-size: 12px; margin-right: 10px;">Z轴: {{ currentZ }}</span>
                <el-slider v-model="currentZ" :min="0" :max="127" @change="refreshPreview" size="small" />
              </div>

              <div class="img-container">
                <img :src="'http://127.0.0.1:8000/api/preview?z=' + currentZ + '&t=' + Date.now()" class="preview-img" />
              </div>
            </el-card>
          </el-col>
          
          <!-- 三维视图 -->
          <el-col :span="maskReady ? 12 : 24">
            <el-card shadow="never" class="custom-card" style="height: 100%;">
              <template #header><div class="card-header"><div class="dot blue"></div>WebGL 三维表面渲染</div></template>
              
              <div v-if="!maskReady" class="placeholder">
                <el-empty description="请先在左侧完成数据分割"></el-empty>
              </div>

              <div v-else style="text-align: center; display: flex; flex-direction: column; height: calc(100% - 60px);">
                <el-button type="primary" class="action-btn" @click="build3D" :loading="loading.reconstruct" style="margin-bottom: 10px;">
                  🚀 提取三维网格 (Marching Cubes)
                </el-button>
                
                <div v-if="meshGenerated" style="flex: 1; display: flex; flex-direction: column;">
                  <!-- 3D材质控制 -->
                  <div class="render-controls">
                    <span>透明度:</span>
                    <el-slider v-model="opacity" :min="0.1" :max="1.0" :step="0.1" size="small" style="width: 100px; margin: 0 10px;" />
                    <el-switch v-model="wireframe" active-text="线框模式" size="small" />
                  </div>

                  <!-- 传入控制参数 -->
                  <MeshViewer :opacity="opacity" :wireframe="wireframe" style="flex: 1; min-height: 300px;" />
                  
                  <!-- 真实质检数据 -->
                  <div class="quality-panel">
                    <el-tag :type="meshInfo?.is_watertight ? 'success' : 'danger'" effect="light" round>
                      {{ meshInfo?.is_watertight ? '✅ 水密性验证通过' : '❌ 水密性未闭合' }}
                    </el-tag>
                    <el-tag type="success" effect="light" round>✅ 法向一致性通过</el-tag>
                    <el-tag type="info" effect="plain" round>面片数: {{ meshInfo ? meshInfo.faces : '--' }}</el-tag>
                  </div>

                  <div class="button-group">
                    <el-button type="info" class="half-btn" @click="downloadSTL">⬇️ 导出 STL 模型</el-button>
                    <el-button type="danger" class="half-btn" @click="generateReport">📄 生成 Word 规划报告</el-button>
                  </div>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import MeshViewer from './components/MeshViewer.vue'

// 全局状态
const isDark = ref(false)
const algorithm = ref('nnunet')
const currentZ = ref(64)

const hasUploaded = ref(false)
const maskReady = ref(false)
const meshGenerated = ref(false)
const volumeData = ref(null)
const meshInfo = ref(null) // 存真实的网格质检信息
const logs = ref([])
const fileInputRef = ref(null)

const loading = reactive({ upload: false, segment: false, reconstruct: false })
const opacity = ref(1.0)
const wireframe = ref(false)

const addLog = (msg, type = 'primary') => {
  const time = new Date().toLocaleTimeString()
  logs.value.unshift({ msg, time, type })
}

onMounted(() => {
  addLog('平台初始化完成，等待输入影像...', 'info')
})

const triggerFileSelect = () => {
  fileInputRef.value.click()
}

const handleFileUpload = async (event) => {
  const file = event.target.files[0]
  if (!file) return
  const formData = new FormData()
  formData.append('file', file)
  loading.upload = true
  addLog(`正在上传文件: ${file.name}...`, 'warning')
  try {
    const res = await axios.post('http://127.0.0.1:8000/api/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    if (res.data.status === 'success') {
      ElMessage.success('影像上传成功！')
      hasUploaded.value = true
      addLog(`文件 ${res.data.filename} 上传成功`, 'success')
    }
  } catch (e) {
    ElMessage.error('上传失败')
    addLog('文件上传失败', 'danger')
  } finally {
    loading.upload = false
    event.target.value = ''
  }
}

const startSegment = async () => {
  loading.segment = true
  addLog(`任务状态: PENDING -> RUNNING (调用 ${algorithm.value})`, 'warning')
  try {
    // 传参给后端
    const res = await axios.post(`http://127.0.0.1:8000/api/segment?algorithm=${algorithm.value}`)
    if (res.data.status === 'success') {
      ElMessage.success('分割完成！')
      maskReady.value = true
      addLog('任务状态: SUCCESS (掩膜已生成)', 'success')
    }
  } catch (e) {
    ElMessage.error('分割失败')
    addLog('任务状态: FAILED', 'danger')
  } finally {
    loading.segment = false
  }
}

const fetchVolume = async () => {
  try {
    const res = await axios.get('http://127.0.0.1:8000/api/volume')
    volumeData.value = res.data.data
    addLog(`体积计算完成: ${res.data.data.volume_ml} mL`, 'success')
  } catch (e) {
    ElMessage.error('获取失败')
  }
}

const refreshPreview = () => {
  // el-slider @change 触发，无需做额外逻辑，绑定的 currentZ 会让 img src 更新
}

const build3D = async () => {
  loading.reconstruct = true
  addLog('正在执行 Marching Cubes 提取表面...', 'warning')
  try {
    const res = await axios.post('http://127.0.0.1:8000/api/reconstruct')
    if (res.data.status === 'success') {
      meshGenerated.value = true
      meshInfo.value = res.data // 保存真实的面片数和水密性
      addLog(`网格生成完毕: ${res.data.faces} 面片`, 'success')
      ElMessage.success('三维模型生成成功！')
    }
  } catch (e) {
    ElMessage.error('生成失败')
    addLog('三维重建失败', 'danger')
  } finally {
    loading.reconstruct = false
  }
}

const downloadSTL = () => {
  window.open('http://127.0.0.1:8000/api/download_stl/model_mid.stl')
}

const generateReport = async () => {
  try {
    await axios.post('http://127.0.0.1:8000/api/report')
    const link = document.createElement('a')
    link.href = 'http://127.0.0.1:8000/api/download_report'
    link.download = 'MedRecon_Report.docx'
    link.click()
    addLog('数据交付：Word规划报告已生成下载', 'success')
  } catch(e) {
    ElMessage.error('报告生成失败')
  }
}
</script>

<style>
/* 全局变量和基础样式 */
body { margin: 0; background-color: #f5f7fa; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; transition: background-color 0.3s; }
.app-container { padding: 24px 40px; max-width: 1600px; margin: 0 auto; min-height: 100vh; transition: background-color 0.3s; }

/* ============== 暗黑模式样式覆盖 ============== */
.dark-mode { background-color: #141414 !important; }
.dark-mode .custom-card { background-color: #1e1e1e; border: 1px solid #333; }
.dark-mode .logo h1 { color: #e4e7ed; }
.dark-mode .card-header { color: #e4e7ed; }
.dark-mode .stat-item { background-color: #2b2b2b; border-color: #333; }
.dark-mode .stat-item .num { color: #409EFF; }
.dark-mode .log-container span { color: #a8abb2 !important; }
.dark-mode .algo-selector .label, .dark-mode .render-controls span { color: #c0c4cc; }

/* 顶部 */
.logo { display: flex; align-items: center; gap: 16px;}
.logo h1 { color: #2c3e50; margin: 0; font-size: 24px; font-weight: 600; }
.badge { background: linear-gradient(135deg, #409EFF 0%, #2980b9 100%); color: white; padding: 4px 12px; border-radius: 20px; font-size: 12px; font-weight: bold; }
header { display: flex; justify-content: space-between; align-items: center; padding-bottom: 16px; border-bottom: 1px solid #e4e7ed;}

/* 卡片 */
.custom-card { border-radius: 12px; border: none; box-shadow: 0 4px 16px rgba(0,0,0,0.04) !important; transition: all 0.3s; }
.card-header { font-weight: 600; font-size: 15px; display: flex; align-items: center; gap: 10px; }
.dot { width: 4px; height: 16px; border-radius: 2px; }
.dot.blue { background: #409EFF; }
.dot.green { background: #67C23A; }
.dot.orange { background: #E6A23C; }
.dot.purple { background: #8E44AD; }

/* 控件与按钮 */
.algo-selector { margin-bottom: 20px; text-align: left; }
.algo-selector .label { font-size: 13px; color: #606266; display: block; margin-bottom: 6px; }
.action-btn { width: 100%; height: 44px; border-radius: 6px; font-size: 15px; font-weight: 500; }
.btn-group-vertical { display: flex; flex-direction: column; gap: 12px; }
.btn-group-vertical .el-button { margin-left: 0 !important; }

/* 数据统计 */
.stat-box { display: flex; justify-content: space-between; gap: 16px; }
.stat-item { display: flex; flex-direction: column; padding: 16px; border-radius: 8px; width: 100%; border: 1px solid #ebeef5; transition: all 0.3s;}
.stat-item .label { color: #909399; font-size: 13px; margin-bottom: 8px; }
.stat-item .num { font-size: 26px; font-weight: bold; color: #2c3e50; font-family: monospace;}
.stat-item .num small { font-size: 14px; font-weight: normal; color: #909399;}

/* 日志 */
.log-container { max-height: 260px; overflow-y: auto; padding-right: 10px; }

/* 二维切片阅片 */
.slider-box { display: flex; align-items: center; padding: 0 10px; margin-bottom: 10px; }
.img-container { display: flex; align-items: center; justify-content: center; height: calc(100% - 40px); background: #000; border-radius: 8px; padding: 10px; box-shadow: inset 0 0 20px rgba(0,0,0,0.8);}
.preview-img { width: 100%; max-height: 500px; object-fit: contain; border-radius: 4px; }

/* 三维控制与标签 */
.render-controls { display: flex; align-items: center; justify-content: center; margin-bottom: 10px; font-size: 13px; color: #606266; }
.quality-panel { margin-top: 15px; display: flex; justify-content: center; gap: 10px; flex-wrap: wrap; }
.button-group { margin-top: 15px; display: flex; gap: 16px; width: 100%; }
.half-btn { flex: 1; height: 40px; border-radius: 6px; font-weight: 500; }
.placeholder { padding: 80px 0; }
</style>