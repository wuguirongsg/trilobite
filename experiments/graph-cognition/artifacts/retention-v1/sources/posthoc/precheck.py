import sys,gzip,json,hashlib
from pathlib import Path
sys.path.insert(0,'/Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition')
import retention_run as run
from retention_review import truth_check
import evidence_worlds as worlds
from continual_memory import case,key
from evidence_review import validate_data
p=Path('/private/tmp/trilobite-graph-e3b-confirm')
m=json.loads((p/'metadata.json').read_text());run.validate_sources(m)
with gzip.open(p/'data.json.gz','rt') as f:d={k:[worlds.EvidenceWorld(**v) for v in a] for k,a in json.load(f).items()}
validate_data(m,d);truth_check(d,m['config'])
sets={part:{key(case(w,i,'A',1)) for g,a in d.items() if (g.startswith(part+'/') if part in ('train','dev') else not g.startswith(('train/','dev/'))) for w in a for i in range(3)} for part in ('train','dev','hidden')}
assert not sets['train'] & sets['dev'] and not sets['train'] & sets['hidden'] and not sets['dev'] & sets['hidden']
old=Path('/Users/wuguirong/sourceCode/trilobite/experiments/graph-cognition/artifacts/continual-v1/data.json.gz')
with gzip.open(old,'rt') as f:old_data=json.load(f)
old_keys={key(case(worlds.EvidenceWorld(**v),i,'A',1)) for a in old_data.values() for v in a for i in range(3)}
assert not set.union(*sets.values()) & old_keys
out={'datasets':len(d),'graph_records':sum(map(len,d.values())),'dual_oracle':True,'train_dev_hidden_input_disjoint':True,'e3a_input_disjoint':True,'unique_input_queries':{k:len(v) for k,v in sets.items()},'coverage':run.diagnostic_coverage(d,m['config'])}
(p/'precheck.json').write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out),flush=True)
