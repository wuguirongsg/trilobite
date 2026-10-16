function toolbarState(state) {
  const button = document.getElementById('controls');
  if (!button) return;
  document.getElementById('control-state').textContent = state.privacy ? '隐私模式' : state.handover ? '你来操作' : state.operating ? 'Agent 操作中' : state.connected ? '手动浏览' : '未连接';
  button.setAttribute('aria-expanded', String(state.open));
}
