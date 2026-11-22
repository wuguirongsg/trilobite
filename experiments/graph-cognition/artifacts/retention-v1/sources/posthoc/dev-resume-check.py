import sys,json,gzip
from pathlib import Path
import torch
sys.path.insert(0,'/Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition')
import retention_run as run
from continual_models import ContinualCircuit
from continual_memory import stream
from retention_train import restore_learning,train_chunk,learning_state,tensor_tree_equal
import evidence_worlds as worlds
p=Path('/private/tmp/trilobite-graph-e3b-development')
torch.set_num_threads(1);torch.use_deterministic_algorithms(True)
m=json.loads((p/'metadata.json').read_text());c=m['config'];run.validate_sources(m)
with gzip.open(p/'data.json.gz','rt') as f:d={k:[worlds.EvidenceWorld(**v) for v in a] for k,a in json.load(f).items()}
with gzip.open(p/'seed-0-partial.json.gz','rt') as f:r=json.load(f)
passed=[]
for mode,detail in r['models'].items():
 for number,(name,predicate) in enumerate(zip(run.STAGES,run.PREDICATES),1):
  family,version=('A',2) if name=='A2' else (name,1)
  examples=stream(d['train/'+name],family,version,c['order_seed']+number)
  for offset in c['resume_offsets']:
   prefix=f'{mode}-0-stage{number}-offset{offset}'
   before=torch.load(p/(prefix+'-before.pt'),weights_only=True);after=torch.load(p/(prefix+'-after.pt'),weights_only=True)
   model=ContinualCircuit(run.load_base(c,0),0)
   opt,mem=restore_learning(model,before,mode,c,predicate)
   receipt=train_chunk(model,opt,mode,examples[offset:offset+24],mem,c);receipt['offset']=offset
   assert receipt==detail['stages'][number-1]['trace'][offset//24],prefix
   assert tensor_tree_equal(learning_state(model,opt,mem,number,offset+24),after),prefix
   passed.append(prefix)
print(json.dumps({'development_modes':list(r['models']),'exact_resume_receipts':passed}),flush=True)
