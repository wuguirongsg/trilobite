#!/usr/bin/env python3
"""Explicit integration probes, not product adapters or real Agent acceptance.

Downloads test libraries only into --data-root. Requires network on cold cache
and an installed Playwright Chromium. Never point this at real application data.
"""
import argparse
import sys

REPO = __import__('pathlib').Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'sidecar'))
import asyncio
import json
import shutil
from pathlib import Path

from tlb_agent.presentations.schema import Draft, Manifest, Dependency
from tlb_agent.presentations.service import PresentationService
from tlb_agent.voice.results import ResultStore, PresentMarkdown

ROOT = None
OUTPUT = None
SCHEMA = {'type':'object','properties':{name:{'type':'number','minimum':-5,'maximum':5} for name in ['a','h','k']},'required':['a','h','k']}

async def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    service = PresentationService(ROOT)
    draft = Draft(title='抛物线与参数变化',summary='修改参数观察开口、顶点与函数值。',manifest=Manifest(
        dependencies=[Dependency(package='jsxgraph',version='1.14.3',assets=['distrib/jsxgraphcore.js','distrib/jsxgraph.css'])],
        state_schema=SCHEMA,initial_state={'a':1,'h':0,'k':0}),files={'index.html':'''<!doctype html><html lang="zh-CN"><head><title>抛物线</title>
<link rel="stylesheet" href="deps/jsxgraph/distrib/jsxgraph.css"><style>#plot{width:100%;height:440px;background:white;border:1px solid #ccc;border-radius:8px}output{display:block;font-size:18px}h1{margin-bottom:8px}</style>
<script src="deps/jsxgraph/distrib/jsxgraphcore.js"></script></head><body>
<h1>改变参数，理解抛物线</h1><p>比较开口方向、顶点位置与同一点的函数值。</p>
<div class="presentation-explain"><main class="presentation-stage"><div id="plot"></div></main><aside class="presentation-controls">
<output id="formula"></output><label for="a">开口系数 a</label><input aria-label="a" id="a" type="range" min="-3" max="3" step="0.25">
<label for="h">水平位置 h</label><input aria-label="h" id="h" type="range" min="-3" max="3" step="0.25">
<p id="vertex"></p><p>x=2 时：<strong id="sample"></strong></p><button id="reset">恢复初始参数</button></aside></div>
<script>(async()=>{const api=await Presentation.connect();let state={...api.initialState};
const board=JXG.JSXGraph.initBoard('plot',{boundingbox:[-5,8,5,-4],axis:true,showCopyright:false,showNavigation:false});
const curve=board.create('curve',[x=>x,x=>state.a*(x-state.h)**2+state.k,-5,5],{strokeColor:'#5b12ff',strokeWidth:3,doAdvancedPlot:false,numberPointsHigh:400,numberPointsLow:200,RDPsmoothing:false});
curve.rendNode.id='function-curve';board.create('point',[()=>state.h,()=>state.k],{name:'顶点',fixed:true,strokeColor:'#5b12ff',fillColor:'#5b12ff'});
function render(){board.fullUpdate();document.querySelector('#formula').textContent=`y = ${state.a} × (x − ${state.h})² + ${state.k}`;
document.querySelector('#vertex').textContent=`顶点：(${state.h}, ${state.k})`;
document.querySelector('#sample').textContent=String(state.a*(2-state.h)**2+state.k);
for(const key of ['a','h'])document.querySelector('#'+key).value=state[key];}
const schema={type:'object',properties:{a:{type:'number',minimum:-5,maximum:5},h:{type:'number',minimum:-5,maximum:5},k:{type:'number',minimum:-5,maximum:5}},required:['a','h','k']};
api.register({serialize:()=>state,restore:async value=>{state={...value};render()},actions:{set_parameters:{inputSchema:schema,run:async args=>{state={...args};render()}}},dispose:()=>JXG.JSXGraph.freeBoard(board)});
for(const key of ['a','h'])document.querySelector('#'+key).addEventListener('input',e=>{state[key]=Number(e.target.value);render();api.changed()});
document.querySelector('#reset').onclick=()=>{state={...api.initialState};render();api.changed()};render();api.ready({summary:'拖动参数观察图形'});})();</script></body></html>'''
    },checks=[{'selector':'#function-curve','svg_path':True},{'selector':'#a','fill':'-2'},
              {'selector':'#sample','text':'-8'},{'state':{'a':-2}},
              {'action':'set_parameters','args':{'a':0.5,'h':-1,'k':1},'state':{'a':0.5,'h':-1,'k':1}},
              {'selector':'#sample','text':'5.5'},{'selector':'#function-curve','svg_path':True}])
    identifier=service.store.draft(draft,'probe')
    service.start(identifier,'probe')
    await service.tasks[identifier]
    job=service.job(identifier)
    assert job['status']=='prepared',job
    service.start(identifier,'probe',validate=True)
    await service.tasks[identifier]
    job=service.job(identifier)
    assert job['status']=='validated',job
    result=ResultStore(ROOT).present(PresentMarkdown(title=draft.title,markdown=draft.summary),thread_id='probe',turn_id='probe:assistant',operation='probe:'+job['package_id'],kind='presentation',payload={'package_id':job['package_id']})
    # A new service object reads the archived package without preparing again.
    restarted=PresentationService(ROOT)
    lease=restarted.open(result['result_id'],result['revision'])
    assert lease['initial_state']=={'a':1,'h':0,'k':0}
    restarted.close(lease['lease_id'])
    OUTPUT.mkdir(parents=True,exist_ok=True)
    evidence=service.store.root/'validation'/job['package_id']
    for path in evidence.iterdir():shutil.copyfile(path,OUTPUT/path.name)
    (OUTPUT/'job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2))
    (OUTPUT/'draft.json').write_text(draft.model_dump_json(indent=2))
    print(json.dumps({'status':job['status'],'package_id':job['package_id'],'checks':job['evidence']['checks'],'output':str(OUTPUT),'restored_after_service_recreation':True},ensure_ascii=False))
    for item in [service,restarted]:
        if item.origin:await asyncio.to_thread(item.origin.close)


async def bundle_probe():
    root=ROOT
    service=PresentationService(root)
    draft=Draft(title='向量长度实验',manifest=Manifest(build_mode='browser-bundle',dependencies=[
        Dependency(package='gl-matrix',version='3.4.3')],initial_state={'x':1},state_schema={
        'type':'object','properties':{'x':{'type':'number','minimum':-10,'maximum':10}},'required':['x']}),
        files={'index.html':'<!doctype html><html><body><h1>向量长度实验</h1><p>v=(x,2,3)，长度平方：</p><output id="value"></output><script type="module" src="app.js"></script></body></html>',
        'app.js':'''import { vec3 } from 'gl-matrix';
const api=await Presentation.connect();let state={...api.initialState};
function render(){document.querySelector('#value').textContent=String(vec3.squaredLength(vec3.fromValues(state.x,2,3)))}
api.register({serialize:()=>state,restore:async s=>{state={...s};render()},actions:{set_x:{
inputSchema:{type:'object',properties:{x:{type:'number',minimum:-10,maximum:10}},required:['x']},
run:async args=>{state={...args};render()}}}});render();api.ready();'''
        },checks=[{'selector':'#value','text':'14'},{'action':'set_x','args':{'x':2},'state':{'x':2}},{'selector':'#value','text':'17'}])
    package_id=await service.prepare(draft)
    evidence=await service.validate(package_id,draft.checks)
    output=OUTPUT
    output.mkdir(exist_ok=True,parents=True)
    (output/'bundle-receipt.json').write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence))
    if service.origin:await asyncio.to_thread(service.origin.close)



if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', choices=['math', 'bundle'], default='math')
    args=parser.parse_args()
    ROOT=args.data_root.resolve()
    OUTPUT=args.output.resolve()
    asyncio.run(main() if args.mode == 'math' else bundle_probe())
