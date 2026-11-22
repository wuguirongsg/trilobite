import json
from pathlib import Path
p=Path('/private/tmp/trilobite-graph-e3b-confirm')
s=json.loads((p/'summary.json').read_text())['old_full'];c=json.loads((p/'metadata.json').read_text())['config'];out={}
for mode in c['modes']:
 failures=[]
 for group,fields in s['basic'][mode].items():
  for metric,value in fields.items():
   if value is None:continue
   k='mean_'+metric+('_max' if metric=='unknown_false_definite' else '')
   limit=c['basic_gates'][k];maximum=metric=='unknown_false_definite'
   if (value['mean']>limit if maximum else value['mean']<limit):failures.append({'part':'basic','group':group,'metric':metric,'comparison':'mean_max' if maximum else 'mean_min','value':value['mean'],'limit':limit})
   if metric in ('memory_f1','target_f1','six_correct') and value['min']<c['basic_gates']['seed_floor_f1_and_six']:failures.append({'part':'basic','group':group,'metric':metric,'comparison':'seed_min','value':value['min'],'limit':c['basic_gates']['seed_floor_f1_and_six']})
 for group,cases in s['paired'][mode].items():
  for case,fields in cases.items():
   for metric in ('target_f1','memory_f1','pair_six_correct','conflict_recall','flip_rate','spoiled_given_base_correct','unknown_false_support'):
    value=fields[metric];limit=c['pair_gates'][metric];maximum=metric in ('flip_rate','spoiled_given_base_correct','unknown_false_support')
    if value is None or (value['mean']>limit if maximum else value['mean']<limit):failures.append({'part':'paired','group':group,'case':case,'metric':metric,'comparison':'mean_max' if maximum else 'mean_min','value':None if value is None else value['mean'],'limit':limit})
   if fields['pair_six_correct']['min']<c['pair_gates']['seed_floor']:failures.append({'part':'paired','group':group,'case':case,'metric':'pair_six_correct','comparison':'seed_min','value':fields['pair_six_correct']['min'],'limit':c['pair_gates']['seed_floor']})
 out[mode]=failures
(p/'j7_failure_analysis.json').write_text(json.dumps({'posthoc':True,'models':out},indent=2)+'\n')
print(json.dumps(out))
