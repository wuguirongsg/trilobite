"""CEF auto-hide regression: real macOS wheel and pointer events.

Requires a built bundle, visible macOS session, Xcode's Swift compiler and OS
Post Event permission. Run with the sidecar Python environment. The native helper
only posts over this probe's own foreground window. CDP inspects renderer state;
no generic test command or website bridge is added to the production host.
"""
import os, pathlib, tempfile, subprocess, time, threading, socket, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright
root=pathlib.Path(tempfile.mkdtemp(prefix='tlb-cef-tab-ui-'))
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  title='原页面 A' if self.path=='/a' else '新页面 B'
  body=f'<html><head><title>{title}</title><style>body{{min-height:4500px;background:linear-gradient(#fff,#b8dbf4)}} input{{margin:24px}}</style></head><body><h1>{title}</h1><label>保留内容<input id="keep"></label><button>测试按钮</button></body></html>'.encode()
  self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def log_message(self,*args): pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
with socket.socket() as sock: sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
url=f'http://127.0.0.1:{server.server_port}'
env=os.environ.copy();env.update(TLB_CEF_DATA_ROOT=str(root),TLB_CEF_DEBUG_PORT=str(port),TLB_CEF_FIXTURE_PORT=str(server.server_port));env['TLB_CEF_CHAT_PIPE']='1';env.pop('TLB_CEF_URL',None)
exe=str(pathlib.Path(__file__).resolve().parents[1]/'target/c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0')
print('root',root,'port',port,flush=True)
with (root/'cef.log').open('w') as log:
 p=subprocess.Popen([exe],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True)
 import queue
 messages=queue.Queue()
 def reader():
  for line in p.stdout:
   try: messages.put(json.loads(line))
   except ValueError: pass
 threading.Thread(target=reader,daemon=True).start()
 def send(value):p.stdin.write(json.dumps(value)+'\n');p.stdin.flush()
 try:
  assert messages.get(timeout=10)=={'type':'ready','version':1}
  send({'type':'connected','version':1})
  # CEF may omit context/target events during initialization. Attach only after
  # its HTTP target listing confirms the content and chrome have loaded.
  import urllib.request
  deadline=time.monotonic()+30
  while time.monotonic()<deadline:
   try:
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list',timeout=1) as response:
     targets=json.load(response)
    if any(t.get('url','').startswith('data:') for t in targets): break
   except Exception: pass
   assert p.poll() is None,p.returncode
   time.sleep(.2)
  else: raise AssertionError('CEF content target never loaded')
  with sync_playwright() as pw:
   for attempt in range(30):
    try: browser=pw.chromium.connect_over_cdp(f'http://127.0.0.1:{port}');break
    except Exception:
     assert p.poll() is None, (p.returncode,(root/'cef.log').read_text());time.sleep(.3)
   for attempt in range(50):
    toolbar=next((pg for context in browser.contexts for pg in context.pages if pg.title()=='浏览器导航'),None)
    first=next((pg for context in browser.contexts for pg in context.pages if pg.url.startswith('data:') and pg.title()!='浏览器导航'),None)
    if toolbar and first: break
    time.sleep(.2)
   assert toolbar is not None and first is not None, 'missing CEF content/chrome context'
   print(toolbar.locator('body').aria_snapshot(),flush=True)
   toolbar.locator('.tab').first.wait_for()
   tc=toolbar.context.new_cdp_session(toolbar)
   fc=first.context.new_cdp_session(first)
   def ev(expr,session=tc):
    r=session.send('Runtime.evaluate',{'expression':expr,'returnByValue':True})
    assert not r.get('exceptionDetails'),r
    return r['result'].get('value')
   def wait(expr,session=tc):
    for _ in range(100):
     if ev(expr,session): return
     time.sleep(.05)
    raise AssertionError(expr)
   def click(selector):
    rect=ev("JSON.stringify((()=>{const e=document.querySelector("+json.dumps(selector)+");if(!e)throw Error('missing element');const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})())")
    point=json.loads(rect)
    for kind in ['mousePressed','mouseReleased']:
     tc.send('Input.dispatchMouseEvent',{'type':kind,**point,'button':'left','clickCount':1})
   native_helper=pathlib.Path(tempfile.gettempdir())/'tlb-native-ui-events'
   subprocess.run(['xcrun','swiftc','-module-cache-path',str(pathlib.Path(tempfile.gettempdir())/'tlb-swift-module-cache'),str(pathlib.Path(__file__).with_name('native-ui-events.swift')),'-o',str(native_helper)],check=True,timeout=60)
   def native(action,x=400,y=300,value=0):
    return subprocess.check_output([str(native_helper),str(p.pid),action,str(x),str(y),str(value)],text=True,timeout=5).strip()
   def height(n): wait('innerHeight==='+str(n))
   def native_click(selector):
    point=json.loads(ev("JSON.stringify((()=>{const r=document.querySelector("+json.dumps(selector)+").getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})())"))
    native('click',point['x'],point['y'])
   print('NATIVE BOUNDS',native('activate'),'POST ACCESS',native('permissions'),flush=True)
   native('scroll',400,300,-160);time.sleep(.7);height(92)
   print('PASS home remains expanded on native wheel',flush=True)
   ev("document.getElementById('address').focus();document.getElementById('address').select()");tc.send('Input.insertText',{'text':url+'/a'});click('#go')
   wait("document.querySelector('.tab.active .label').textContent==='原页面 A'")
   # Real page focus and real OS wheel, not renderer-only CDP scrolling.
   native('click',400,300);native('scroll',400,300,-180)
   height(40)
   native('scroll',400,300,-180);time.sleep(.2)
   assert ev('scrollY',fc)>0
   assert ev('innerHeight',fc)==720,ev('innerHeight',fc)
   assert ev("document.querySelector('.tabsbar').getBoundingClientRect().height===40")
   import base64
   out=pathlib.Path(__file__).resolve().parents[3]/'output/playwright';out.mkdir(parents=True,exist_ok=True)
   def capture(name): (out/(name+'.png')).write_bytes(base64.b64decode(tc.send('Page.captureScreenshot',{})['data']))
   capture('cef-autohide-collapsed')
   print('PASS native wheel collapses only address row; page grows by 52px',flush=True)
   native('move',400,8);height(92)
   assert ev('innerHeight',fc)==668
   capture('cef-autohide-revealed')
   native('move',400,300);time.sleep(.15);assert ev('innerHeight')==92
   height(40)
   print('PASS top hover reveals; leaving delays collapse',flush=True)
   native('move',400,8);height(92);native_click('#address')
   wait("document.activeElement.id==='address'")
   ev("document.getElementById('address').select()")
   tc.send('Input.insertText',{'text':'https://example.invalid/draft'})
   native('move',400,300);time.sleep(.8);height(92)
   assert ev("document.getElementById('address').value").endswith('/draft')
   print('PASS editing pins address row and preserves draft away from pointer',flush=True)
   native('click',400,300);height(40)
   print('NOTE system menu selection/dismissal requires a separate manual check; pin policy has unit coverage',flush=True)
   # New tab returns to the built-in home and keeps the navigation visible.
   click('.newtab');wait("document.querySelectorAll('.tab').length===2 && document.getElementById('address').dataset.current===''");height(92)
   native('scroll',400,300,-180);time.sleep(.7);height(92)
   click('.tab.active .close');wait("document.querySelectorAll('.tab').length===1");height(92)
   print('PASS new home tab and tab switching restore expanded controls',flush=True)
   # Close with the real pointer away from chrome and the row fully collapsed.
   native('click',400,300);native('scroll',400,300,-180);height(40)
   click('.tab.active .close');assert p.wait(timeout=15)==0,p.returncode
   assert messages.get(timeout=3).get('type')=='stop'
   print('PASS close/stop/exit 0 with address row collapsed; screenshots',out,flush=True)

 finally:
  if p.poll() is None:
   p.terminate()
   try:p.wait(timeout=5)
   except subprocess.TimeoutExpired:p.kill();p.wait()
  print((root/'cef.log').read_text()[-7000:],flush=True)
  server.shutdown()
