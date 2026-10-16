// Host-injected state for the isolated, fixed control document only.
const byId=id=>document.getElementById(id);
byId('connection').textContent=state.connected?'已连接主 Agent':'未连接 · 请从主应用打开';
byId('handover').disabled=!state.connected||state.control===false;
byId('resume').disabled=!state.connected||state.control!==false;
byId('stop').disabled=!state.connected||state.control===false;
byId('privacy').textContent=state.privacy?'关闭隐私模式':'开启隐私模式';
byId('privacy').setAttribute('aria-pressed',String(state.privacy));
byId('status').textContent=state.privacy?'隐私模式：禁止读取当前页，已发送的内容无法撤回。':state.control===false?'你已接管；交还后 Agent 才能继续操作。':state.operating?'Agent 正在操作当前页面。':'可在主 Agent 对话中浏览、分析与操作当前页。';

// Real native key events are handled by ControlKeys; this also supports trusted
// renderer input when debugging the fixed control document over CDP.
if (!document.documentElement.dataset.dismissBound) {
  document.addEventListener('keydown', event => {
    if (event.isTrusted && event.key === 'Escape') document.querySelector('header form').requestSubmit();
  });
  document.documentElement.dataset.dismissBound = 'true';
}
