"""Native CEF control-overlay regression (requires a built bundle and macOS GUI).

Run with the sidecar Python environment containing Playwright. Only dedicated
profiles and a loopback fictional server are used. CDP Input dispatch is needed
because toolbar forms are intentionally canceled by the native host, leaving
Playwright locator actions waiting for a navigation that will never commit.
"""
import os, pathlib, tempfile, subprocess, time, threading, socket, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright
root=pathlib.Path(tempfile.mkdtemp(prefix='tlb-cef-tab-ui-'))
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  title='原页面 A' if self.path=='/a' else '新页面 B'
  body=f'<html><head><title>{title}</title></head><body><h1>{title}</h1><label>保留内容<input id="keep"></label><button>测试按钮</button></body></html>'.encode()
  self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def log_message(self,*args): pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
with socket.socket() as sock: sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
url=f'http://127.0.0.1:{server.server_port}'
env=os.environ.copy();env.update(TLB_CEF_DATA_ROOT=str(root),TLB_CEF_DEBUG_PORT=str(port),TLB_CEF_URL=url+'/a',TLB_CEF_FIXTURE_PORT=str(server.server_port));env['TLB_CEF_CHAT_PIPE']='1'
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
 def op(ident):
  send({'type':'op','id':ident,'op':{'kind':'observe'}})
  deadline=time.monotonic()+10
  while time.monotonic()<deadline:
   value=messages.get(timeout=10)
   if value.get('type')=='op_result' and value.get('id')==ident:return value
  raise AssertionError('missing response')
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
    if any(t.get('title')=='原页面 A' for t in targets): break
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
    first=next((pg for context in browser.contexts for pg in context.pages if pg.url==url+'/a'),None)
    if toolbar and first: break
    time.sleep(.2)
   assert toolbar is not None and first is not None, 'missing CEF content/chrome context'
   print(toolbar.locator('body').aria_snapshot(),flush=True)
   toolbar.locator('.tab').first.wait_for()
   first.locator('#keep').fill('切回后仍然保留')
   tc=toolbar.context.new_cdp_session(toolbar)
   fc=first.context.new_cdp_session(first)
   def ev(expr,session=tc):
    r=session.send('Runtime.evaluate',{'expression':expr,'returnByValue':True})
    assert not r.get('exceptionDetails'),r
    return r['result'].get('value')
   def wait(expr):
    for _ in range(100):
     if ev(expr): return
     time.sleep(.05)
    raise AssertionError(expr)
   def click(selector):
    rect=ev("JSON.stringify((()=>{const e=document.querySelector("+json.dumps(selector)+");if(!e)throw Error('missing element');const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})())")
    point=json.loads(rect)
    for kind in ['mousePressed','mouseReleased']:
     tc.send('Input.dispatchMouseEvent',{'type':kind,**point,'button':'left','clickCount':1})
   def active(): return ev("document.querySelector('.tab.active').dataset.tabId")
   aid=active()
   assert ev("document.getElementById('go').hidden")
   assert ev("document.querySelector('button.open')===null && document.querySelector('.mode')===null")
   assert ev("innerWidth",fc)==ev("innerWidth"),(ev("innerWidth",fc),ev("innerWidth"))
   print('PASS webpage fills window; no fixed right pane or redundant buttons',flush=True)
   # A trusted input event reveals the in-field navigation arrow.
   ev("document.getElementById('address').focus();document.getElementById('address').select()")
   tc.send('Input.insertText',{'text':url+'/b'})
   wait("!document.getElementById('go').hidden")
   click('#go');wait("document.querySelector('.tab.active .label').textContent==='新页面 B'")
   wait("document.getElementById('go').hidden")
   print('PASS dynamic inline arrow navigates and hides after commit',flush=True)
   click('#controls');wait("document.getElementById('controls').getAttribute('aria-expanded')==='true'")
   panel=next(pg for context in browser.contexts for pg in context.pages if pg.title()=='Trilobite · 浏览器控制')
   pc=panel.context.new_cdp_session(panel)
   def pclick(selector):
    point=ev("JSON.stringify((()=>{const r=document.querySelector("+json.dumps(selector)+").getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})())",pc)
    for kind in ['mousePressed','mouseReleased']:pc.send('Input.dispatchMouseEvent',{'type':kind,**json.loads(point),'button':'left','clickCount':1})
   assert ev("document.querySelector('textarea')===null",pc)
   pclick('#privacy');wait("document.getElementById('control-state').textContent==='隐私模式'")
   assert op('privacy')['ok'] is False
   pclick('#privacy');wait("document.getElementById('control-state').textContent==='手动浏览'")
   pclick('#handover');wait("document.getElementById('control-state').textContent==='你来操作'")
   assert op('handover')['ok'] is False
   pclick('#resume');wait("document.getElementById('control-state').textContent==='手动浏览'")
   assert op('resumed')['ok'] is True
   pclick('#stop');wait("document.getElementById('control-state').textContent==='你来操作'")
   assert op('stopped')['ok'] is False
   pclick('#resume');wait("document.getElementById('control-state').textContent==='手动浏览'")
   print('PASS private-pipe controls: privacy, handover, resume, stop gates',flush=True)
   import base64
   (root/'controls.png').write_bytes(base64.b64decode(pc.send('Page.captureScreenshot',{})['data']))
   pclick('header button');wait("document.getElementById('controls').getAttribute('aria-expanded')==='false'")
   click('#controls');wait("document.getElementById('controls').getAttribute('aria-expanded')==='true'")
   pc.send('Input.dispatchKeyEvent',{'type':'rawKeyDown','key':'Escape','windowsVirtualKeyCode':27})
   pc.send('Input.dispatchKeyEvent',{'type':'keyUp','key':'Escape','windowsVirtualKeyCode':27})
   wait("document.getElementById('controls').getAttribute('aria-expanded')==='false'")
   assert ev("getComputedStyle(document.querySelector('.tabsbar')).webkitAppRegion==='drag'")
   assert ev("getComputedStyle(document.querySelector('.tab')).webkitAppRegion==='no-drag'")
   (root/'toolbar.png').write_bytes(base64.b64decode(tc.send('Page.captureScreenshot',{})['data']))
   (root/'page.png').write_bytes(base64.b64decode(fc.send('Page.captureScreenshot',{})['data']))
   print('PASS controls close; titlebar blank area drag/no-drag exclusions',flush=True)
   print('SCREENSHOTS',root,flush=True)
   click('.tab.active .close')
   assert p.wait(timeout=15)==0,p.returncode
   assert 'C0 titlebar drag regions applied:' in (root/'cef.log').read_text()
   print('PASS native shutdown with hidden overlay exit 0; native drag regions applied',flush=True)

 finally:
  if p.poll() is None:
   p.terminate()
   try:p.wait(timeout=5)
   except subprocess.TimeoutExpired:p.kill();p.wait()
  print((root/'cef.log').read_text()[-7000:],flush=True)
  server.shutdown()
