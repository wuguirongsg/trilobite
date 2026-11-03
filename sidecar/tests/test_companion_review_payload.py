import copy
import json

import pytest

from tlb_agent.core.companion_review import TaskReview
from tlb_agent.core.companion_review_payload import ReviewPayload, reading_schema


def test_large_review_spills_catalogs_without_losing_contract_or_originals(monkeypatch):
    monkeypatch.setattr('tlb_agent.core.companion_review_payload.REVIEW_INPUT_TOKENS', 6000)
    payload = {'goal':{'statement':'当前目标'}, 'current_node':{'node_id':'n','success_signal':'完整验收标准'},
        'action_policy':{'file_write':'deny'}, 'human_decisions':[{'status':'rejected','reason':'用户拒绝'}],
        'management_context':{'user_requirements':[{'content':'必须保留取消'}]},
        'plan':[{'node_id':str(i),'title':'计划'+str(i),'success_signal':'旧标准'*1000} for i in range(16)],
        'evidence':[{'evidence_id':f'e{i}','name':'shell_exec','ok':True,'stale_task_revision':i==0,
            'output':f'ORIGINAL_{i}'+'x'*10000} for i in range(80)],
        'current_tools':[{'evidence_id':f'c{i}','name':'read_file','ok':True,'output':'y'*10000} for i in range(80)]}
    original = copy.deepcopy(payload)
    builder = ReviewPayload('r')
    packed = builder.pack(payload, '核对事实', reading_schema(TaskReview))
    assert payload == original
    for key in ('goal','action_policy','human_decisions'):
        assert packed[key] == payload[key]
    assert packed['management_context']['user_requirements'] == payload['management_context']['user_requirements']
    assert packed['current_node']['success_signal'] == '完整验收标准'
    assert not packed['context_budget']['over_target']
    assert len(json.dumps(packed)) < len(json.dumps(payload)) / 5
    catalog = builder.sources[packed['older_evidence']['reference']]
    # The saved catalog must not shrink along with its displayed window.
    assert len(catalog) == 80 and catalog[0]['evidence_id'] == 'e0' and catalog[0]['stale_task_revision']
    assert builder.sources[catalog[0]['reference']]['output'] == payload['evidence'][0]['output']
    assert 'ORIGINAL_0' not in str(packed)


def test_authority_over_budget_is_reported_without_truncation_or_failure():
    requirements = [{'content':'不可丢失的用户要求'*5000}]
    packed = ReviewPayload('r').pack({'management_context':{'user_requirements':requirements}}, '', TaskReview)
    assert packed['management_context']['user_requirements'] == requirements
    assert packed['context_budget']['over_target']


def test_reading_envelope_rejects_missing_or_ambiguous_decision():
    schema = reading_schema(TaskReview)
    decision = {'action':'wait','reason':'等A','public_update':'等待'}
    assert schema.model_validate({'decision':decision}).decision.action == 'wait'
    for value in ({}, {'read_requests':[{'reference':'r'}], 'decision':decision}):
        with pytest.raises(ValueError): schema.model_validate(value)


def test_requested_originals_take_priority_over_historical_catalogs(monkeypatch):
    monkeypatch.setattr('tlb_agent.core.companion_review_payload.REVIEW_INPUT_TOKENS', 6000)
    pages = [{'reference':f'proof:{i}', 'offset':0, 'content':f'REQUESTED_{i}'+'原文'*700,
        'total_chars':1411, 'next_offset':None} for i in range(3)]
    payload = {'goal':{'statement':'当前目标'},
        'current_node':{'node_id':'n','success_signal':'不可缩减的当前标准'},
        'action_policy':{'file_write':'deny'}, 'human_decisions':[{'status':'rejected'}],
        'management_context':{'user_requirements':[{'content':'保留用户新要求'}]},
        'evidence_catalog':[{'evidence_id':f'e{i}','reference':f'source:{i}',
            'preview':'旧摘要'*80} for i in range(60)], 'read_results':pages}
    before = copy.deepcopy(payload)
    packed = ReviewPayload('r').pack(payload, '核对原文', TaskReview)
    assert packed['read_results'] == pages
    assert not packed['context_budget']['over_target']
    assert len(packed['evidence_catalog']) < len(payload['evidence_catalog'])
    for key in ('goal','action_policy','human_decisions'):
        assert packed[key] == payload[key]
    assert packed['management_context']['user_requirements'] == payload['management_context']['user_requirements']
    assert payload == before


def test_requested_pages_survive_irreducible_authority_over_target():
    requirements = [{'content':'不可丢失的用户要求'*5000}]
    pages = [{'reference':f'proof:{i}','offset':0,'content':str(i)*4000} for i in range(3)]
    packed = ReviewPayload('r').pack({'management_context':{'user_requirements':requirements},
        'read_results':pages}, '', TaskReview)
    assert packed['read_results'] == pages
    assert packed['management_context']['user_requirements'] == requirements
    assert packed['context_budget']['over_target']
