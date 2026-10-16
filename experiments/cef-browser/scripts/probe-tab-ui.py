"""Native CEF toolbar regression (requires a built bundle and macOS GUI).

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
env=os.environ.copy();env.update(TLB_CEF_DATA_ROOT=str(root),TLB_CEF_DEBUG_PORT=str(port),TLB_CEF_URL=url+'/a',TLB_CEF_FIXTURE_PORT=str(server.server_port));env.pop('TLB_CEF_CHAT_PIPE',None)
exe=str(pathlib.Path(__file__).resolve().parents[1]/'target/c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0')
print('root',root,'port',port,flush=True)
with (root/'cef.log').open('w') as log:
 p=subprocess.Popen([exe],env=env,stdout=log,stderr=log)
 try:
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
   click('.newtab');wait("document.querySelectorAll('.tab').length===2")
   bid=active();assert bid!=aid
   ev("document.getElementById('address').focus();document.getElementById('address').select()")
   tc.send('Input.insertText',{'text':url+'/b'})
   wait("!document.getElementById('go').hidden")
   click('#go');wait("document.querySelector('.tab.active .label').textContent==='新页面 B'")
   click(f'[data-tab-id="{aid}"] .label')
   assert ev("document.getElementById('keep').value",fc)=='切回后仍然保留'
   wait("document.getElementById('address').value==="+json.dumps(url+'/a'))
   print('PASS visible new tab + navigate + original page/input preserved',flush=True)
   click(f'[data-tab-id="{bid}"] .close');wait("document.querySelectorAll('.tab').length===1")
   assert p.poll() is None and active()==aid
   assert ev("document.getElementById('keep').value",fc)=='切回后仍然保留'
   print('PASS closing background tab keeps original active',flush=True)
   click('.newtab');wait("document.querySelectorAll('.tab').length===2");cid=active()
   click(f'[data-tab-id="{aid}"] .label')
   wait("document.querySelector('.tab.active').dataset.tabId==="+json.dumps(aid))
   click(f'[data-tab-id="{aid}"] .close')
   wait("document.querySelectorAll('.tab').length===1")
   assert p.poll() is None and active()==cid
   print('PASS closing initial active tab selects surviving tab',flush=True)
   click('.newtab');wait("document.querySelectorAll('.tab').length===2")
   assert ev("document.querySelector('.tabsbar').getBoundingClientRect().y===0 && document.querySelector('header').getBoundingClientRect().y===40")
   import base64
   (root/'toolbar.png').write_bytes(base64.b64decode(tc.send('Page.captureScreenshot',{})['data']))
   print('SCREENSHOT',root/'toolbar.png',flush=True)
   # CEF Alloy does not implement Browser.getWindowForTarget. Verify toolbar
   # CSS at the supported minimum width using the page's device metrics.
   tc.send('Emulation.setDeviceMetricsOverride',{'width':1024,'height':92,'deviceScaleFactor':2,'mobile':False})
   wait("innerWidth===1024")
   assert ev("document.querySelector('header').getBoundingClientRect().y===40 && document.querySelector('#controls').getBoundingClientRect().right<=innerWidth")
   (root/'toolbar-minimum.png').write_bytes(base64.b64decode(tc.send('Page.captureScreenshot',{})['data']))
   print('PASS toolbar 1024px viewport: tabs and navigation accessible',flush=True)
   # The final tab alone closes the top-level window.
   click('.tab.active .close');wait("document.querySelectorAll('.tab').length===1")
   click('.tab.active .close')
   assert p.wait(timeout=15)==0,p.returncode
   print('PASS last tab closes window exit 0',flush=True)

 finally:
  if p.poll() is None:
   p.terminate()
   try:p.wait(timeout=5)
   except subprocess.TimeoutExpired:p.kill();p.wait()
  print((root/'cef.log').read_text()[-7000:],flush=True)
  server.shutdown()
