import os,time,subprocess,json
from pathlib import Path
root=Path('/Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition')
run=Path('/private/tmp/trilobite-graph-e3b-confirm');dev=Path('/private/tmp/trilobite-graph-e3b-development')
python='/private/tmp/trilobite-graph-e1-venv/bin/python'
deadline=time.monotonic()+3600
while not (run/'gates.json').exists():
 if time.monotonic()>deadline:raise TimeoutError('Formal run did not finish within bounded wait')
 time.sleep(3)
print('formal scores complete, starting frozen review',flush=True)
with open('/private/tmp/trilobite-graph-e3b-review.log','w') as out:
 subprocess.run(['rtk','proxy',python,str(root/'retention_review.py'),'--run',str(run),'--development',str(dev)],stdout=out,stderr=subprocess.STDOUT,check=True,timeout=1800)
print('full review complete, starting archive',flush=True)
env=dict(os.environ,MPLCONFIGDIR='/private/tmp/trilobite-graph-cache',XDG_CACHE_HOME='/private/tmp/trilobite-font-cache')
with open('/private/tmp/trilobite-graph-e3b-analyze.log','w') as out:
 subprocess.run(['rtk','proxy',python,str(root/'retention_analyze.py'),'--run',str(run),'--development',str(dev),'--output',str(root/'artifacts/retention-v1')],stdout=out,stderr=subprocess.STDOUT,check=True,env=env,timeout=1800)
print('archive complete',flush=True)
