// Only injected by the native host into its exact fixed local document.
const byId=id=>document.getElementById(id);
byId('connection').textContent=state.connected?'已连接 · 仅对话与页面分析':'未连接 · 请从主应用打开';
byId('message').disabled=!state.connected;
byId('send').disabled=!state.connected||state.busy;
byId('stop').disabled=!state.busy;
byId('attach').disabled=!state.connected||state.busy||state.privacy;
byId('privacy').textContent=state.privacy?'关闭隐私模式':'开启隐私模式';
byId('privacy').setAttribute('aria-pressed',String(state.privacy));
byId('mode').textContent=state.privacy?'隐私模式':'手动浏览';
if(state.privacy)byId('attach').checked=false;
if(state.clear){byId('message').value='';byId('attach').checked=false;}
if(state.draft&&!byId('message').value)byId('message').value=state.draft;
byId('status').textContent=state.status||'勾选后才会读取页面 · 不会自动操作';
byId('process').textContent=state.busy?'处理中':state.messages.length?'已结束':'未开始';
byId('process-note').textContent=state.status||'仅对话与按需文本感知，不会自动导航、点击或输入。';
const thread=byId('thread');
const pinned=thread.scrollHeight-thread.scrollTop-thread.clientHeight<64;
const list=byId('messages');
byId('empty').hidden=state.messages.length>0;
while(list.children.length>state.messages.length)list.lastChild.remove();
state.messages.forEach((message,index)=>{
  let article=list.children[index];
  if(!article){article=document.createElement('article');article.append(document.createElement('div'),document.createElement('p'),document.createElement('div'));list.append(article);}
  article.className='message '+message.role;
  article.children[0].className='author';
  article.children[0].textContent=message.role==='user'?'你':'Trilobite';
  const text=message.text||(state.busy&&index===state.messages.length-1?'正在等待回复…':'未生成回复');
  if(article.children[1].textContent!==text)article.children[1].textContent=text;
  article.children[2].className='page-note';
  article.children[2].textContent=message.page?'附页：'+(message.source||'本次页面可见文本'):'';
});
if(pinned||state.clear)thread.scrollTop=thread.scrollHeight;
