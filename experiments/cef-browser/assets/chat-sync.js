// Only injected by the native host into its exact fixed local document.
const byId=id=>document.getElementById(id);
const operating=!!state.operating;
const userControl=state.control===false;
byId('connection').textContent=state.connected?'已连接 · 仅对话与页面分析':'未连接 · 请从主应用打开';
byId('message').disabled=!state.connected;
byId('send').disabled=!state.connected||state.busy;
byId('operate').disabled=!state.connected||state.busy||userControl;
byId('handover').disabled=!operating;
byId('resume').disabled=!state.connected||!userControl;
byId('stop').disabled=!state.busy;
byId('attach').disabled=!state.connected||state.busy||state.privacy;
byId('privacy').textContent=state.privacy?'关闭隐私模式':'开启隐私模式';
byId('privacy').setAttribute('aria-pressed',String(state.privacy));
byId('mode').textContent=state.privacy?'隐私模式':(operating?'Agent 操作中':(userControl?'你来操作':'手动浏览'));
if(state.privacy)byId('attach').checked=false;
if(state.clear){byId('message').value='';byId('attach').checked=false;}
if(state.draft&&!byId('message').value)byId('message').value=state.draft;
byId('status').textContent=state.status||'勾选后才会读取页面；授权后 Agent 才会操作页面';
byId('process').textContent=state.busy?(operating?'操作中':'处理中'):state.messages.length?'已结束':'未开始';
byId('process-note').textContent=state.status||'由你决定是否让 Agent 操作；未授权时只做对话与按需文本感知。';
const logList=byId('log');
const logLines=Array.isArray(state.log)?state.log:[];
while(logList.children.length>logLines.length)logList.lastChild.remove();
logLines.forEach((text,index)=>{
  let li=logList.children[index];
  if(!li){li=document.createElement('li');logList.append(li);}
  if(li.textContent!==text)li.textContent=text;
});
logList.hidden=logLines.length===0;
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
