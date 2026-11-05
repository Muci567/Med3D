<template>
  <section class="view-pane" :aria-label="title">
    <header class="pane-heading">
      <h2>{{ title }}</h2>
      <span v-if="flipped" class="pane-badge">已镜像</span>
      <div class="pane-actions">
        <button v-if="mirror" type="button" :aria-label="`${title}左右翻转`" :aria-pressed="flipped" title="左右翻转（仅显示）" @click="$emit('flip')">⇋</button>
        <button v-else type="button" aria-label="复位三维视角" title="复位三维视角" @click="$emit('reset')">↺</button>
        <button type="button" :aria-label="`${expanded ? '还原' : '最大化'}${title}`" :title="expanded ? '还原四视图' : '最大化视窗'" @click="$emit('expand')">{{ expanded ? '还原' : '放大' }}</button>
      </div>
    </header>
    <div class="pane-image"><slot /></div>
    <footer v-if="$slots.footer" class="pane-footer"><slot name="footer" /></footer>
  </section>
</template>

<script setup>
defineProps({ title: String, expanded: Boolean, flipped: Boolean, mirror: Boolean })
defineEmits(['expand', 'flip', 'reset'])
</script>

<style scoped>
.view-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; border: 1px solid #354653; border-radius: 6px; background: #090e14; color: #dce7ef; }
.pane-heading { display: flex; flex: 0 0 38px; align-items: center; gap: 8px; padding: 0 12px; background: #19252f; border-bottom: 1px solid #293946; }
h2 { margin: 0; font-size: 13px; font-weight: 600; white-space: nowrap; }
.pane-actions { display: flex; gap: 5px; margin-left: auto; }
button { height: 28px; min-width: 30px; padding: 0 7px; border: 1px solid #455b6b; border-radius: 4px; background: transparent; color: #dce7ef; cursor: pointer; font-size: 12px; }
button:hover, button[aria-pressed=true] { background: #30495b; }
button:focus-visible { outline: 2px solid #79c7ef; outline-offset: 1px; }
.pane-badge { color: #f3cd77; font-size: 11px; }
.pane-image { position: relative; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.pane-footer { display: flex; flex: 0 0 34px; align-items: center; gap: 14px; padding: 0 14px; background: #141e27; font-size: 12px; }
</style>
