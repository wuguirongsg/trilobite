// Pure extraction tests, not a substitute for the native CEF renderer probe.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const script=readFileSync(new URL('../assets/snapshot.js',import.meta.url),'utf8');
function extract({path='/catalog', title='虚构商品', active=false, password=false, hidden=false, count=1}={}) {
  const element={
    getBoundingClientRect:()=>({width:100,height:20,top:5,bottom:25,left:5,right:105}),
    closest:()=>hidden,
  };
  const nodes=Array.from({length:count},()=>({parentElement:element,textContent:'公开文本'}));
  let index=0;
  const document={title,body:{},activeElement:{matches:()=>active},
    querySelectorAll:selector=>selector.startsWith('input')&&password?[element]:[],
    createTreeWalker:()=>({nextNode:()=>nodes[index++]}),
  };
  return JSON.parse(vm.runInNewContext(script,{document,location:{pathname:path,href:'https://example.com'+path+'?token=private#secret'},NodeFilter:{SHOW_TEXT:4},innerHeight:700,innerWidth:1000,URL,getComputedStyle:()=>({visibility:'visible',display:'block'})}));
}
test('snapshot contains visible text only and strips URL query/fragment',()=>{
  const page=extract();assert.equal(page.text,'公开文本');assert.equal(page.url,'https://example.com/catalog');
  assert.equal(extract({hidden:true}).text,'');
});
test('login, captcha, password and active inputs stop collection',()=>{
  for(const options of [{path:'/login'}, {title:'安全验证'}, {password:true}, {active:true}]) {
    assert.deepEqual(extract(options),{blocked:true});
  }
});
test('bounded extraction reports truncation',()=>{
  const page=extract({count:15000});assert.ok(page.text.length<=12000);assert.equal(page.truncated,true);
});
