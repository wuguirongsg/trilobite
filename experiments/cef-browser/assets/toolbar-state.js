function toolbarState(state, labels) {
  const button = document.getElementById('controls');
  if (!button) return;
  document.getElementById('control-state').textContent = state.privacy ? labels.privacy : state.handover ? labels.handover : state.operating ? labels.operating : state.connected ? labels.manual : labels.offline;
  button.setAttribute('aria-expanded', String(state.open));
}
