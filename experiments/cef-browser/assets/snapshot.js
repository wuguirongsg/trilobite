(() => {
  const visible = e => { const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.visibility==='visible'&&s.display!=='none'; };
  const sensitive = /login|signin|passport|captcha|verify|challenge/i.test(location.pathname)
    || /安全验证|登录验证|身份验证|验证码/.test(document.title)
    || [...document.querySelectorAll('input[type=password],input[autocomplete=one-time-code]')].some(visible)
    || document.activeElement?.matches('input,textarea,select,[contenteditable]')
    || [...document.querySelectorAll('iframe')].some(e=>visible(e)&&/login|captcha|verify|passport/i.test(e.src));
  if(sensitive) return JSON.stringify({blocked:true});
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT),parts=[];
  let n,count=0,total=0;
  while((n=walker.nextNode())&&count++<12000&&total<12000){
    const e=n.parentElement;
    if(!e||e.closest('script,style,noscript,input,textarea,select,option,iframe,[contenteditable],[hidden],[aria-hidden=true]')||!visible(e))continue;
    const r=e.getBoundingClientRect();if(r.bottom<0||r.top>innerHeight||r.right<0||r.left>innerWidth)continue;
    const t=n.textContent.trim();if(t){parts.push(t);total+=t.length;}
  }
  const u=new URL(location.href);u.search='';u.hash='';u.username='';u.password='';
  return JSON.stringify({blocked:false,url:u.protocol==='data:'?'本地测试页':u.href,title:document.title.slice(0,200),text:parts.join('\n').slice(0,12000),truncated:total>=12000});
})()
