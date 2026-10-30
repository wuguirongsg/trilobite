import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tlb_agent.voice import read_tools
from tlb_agent.voice.context_queries import read_context, calculate
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService
from tlb_agent.core.settings import AgentSettings


def args(name, **values):
    return read_tools.ARGUMENTS[name].model_validate(values).model_dump()


def test_selected_tools_are_readonly_and_cannot_select_project_or_history_scope():
    names = {s['function']['name'] for s in read_tools.tool_schemas()}
    assert names >= {'read_pdf', 'read_word', 'read_excel', 'read_pptx', 'recall',
                     'search_conversation_history', 'read_conversation_history', 'get_app_config',
                     'search_workspace_semantic', 'search_local_kb', 'read_local_kb_article', 'calculator'}
    assert not names & {'remember', 'write_file', 'query_database', 'switch_project', 'companion_task_dispatch'}
    for name, values in [('recall', {'query': 'x', 'project_id': 'other'}),
                         ('search_conversation_history', {'query': 'x', 'project_scope': '*'}),
                         ('read_conversation_history', {'conversation_id': '../other', 'anchor_message_id': 'm'})]:
        with pytest.raises(ValueError):
            args(name, **values)


def make_document(path, name):
    if name == 'read_word':
        from docx import Document
        doc = Document()
        doc.add_paragraph('Voice project plan ' * 50)
        doc.save(path)
    elif name == 'read_excel':
        from openpyxl import Workbook
        book = Workbook()
        book.active.append(['Voice project plan ' * 50])
        book.save(path)
    elif name == 'read_pptx':
        from pptx import Presentation
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = 'Voice project plan ' * 50
        deck.save(path)
    else:
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=500, height=500)
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 12 Tf 20 450 Td (Voice project plan) Tj ET')
        page[NameObject('/Contents')] = writer._add_object(stream)
        writer.write(path)


@pytest.mark.parametrize('name,suffix', [('read_word', '.docx'), ('read_excel', '.xlsx'), ('read_pptx', '.pptx'), ('read_pdf', '.pdf')])
def test_real_documents_are_paginated_from_scoped_snapshot_without_changing_original(tmp_path, name, suffix):
    path = tmp_path / ('plan' + suffix)
    make_document(path, name)
    original = path.read_bytes()
    result = read_context(name, args(name, file_path=path.name, limit=15), tmp_path, None)
    assert result['content'] and result['next_offset'] == 15 and result['truncated']
    second = read_context(name, args(name, file_path=path.name, offset=15, limit=100), tmp_path, None)
    assert result['content_hash'] == second['content_hash'] and len(result['content_hash']) == 64
    assert 'Voice project plan' in result['content'] + second['content']
    assert path.read_bytes() == original
    link = tmp_path / ('linked' + suffix)
    link.symlink_to(path)
    with pytest.raises((ValueError, OSError)):
        read_context(name, args(name, file_path=link.name), tmp_path, None)


@pytest.mark.parametrize('expression', ['2**9999999', '__import__("os")', '1/0', '1e100', '[1]*100', 'True+1'])
def test_calculator_rejects_scripts_unbounded_numbers_and_invalid_math(expression):
    with pytest.raises(ValueError, match='invalid_calculation'):
        calculate(expression)


def test_calculator_supports_only_bounded_arithmetic():
    assert calculate('(3+4)*2-1/2')['value'] == 13.5


def prepare_data(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    data.mkdir()
    monkeypatch.setenv('TRILOBITE_DATA_DIR', str(data))
    conv = data / 'conversations'
    conv.mkdir()
    index = [{'id': 'one', 'title': '项目一方案', 'projectBinding': {'projectId': 'p1'}},
             {'id': 'two', 'title': '项目二机密', 'projectBinding': {'projectId': 'p2'}}]
    (conv / '_index.json').write_text(json.dumps(index))
    (conv / 'one.json').write_text(json.dumps([
        {'role': 'user', 'messageId': 'u1', 'content': '之前决定独立后台查询'},
        {'role': 'tool', 'messageId': 'private', 'content': 'PRIVATE TOOL'},
        {'role': 'assistant', 'messageId': 'a1', 'content': '保留插话和任务', 'thought': 'PRIVATE THINKING'},
    ]))
    (conv / 'two.json').write_text(json.dumps([{'role': 'user', 'messageId': 'u2', 'content': 'OTHER PROJECT'}]))
    return data


def test_memory_uses_current_project_and_does_not_touch_store(tmp_path, monkeypatch):
    data = prepare_data(tmp_path, monkeypatch)
    for project in ('p1', 'p2'):
        path = data / 'projects' / project / 'scratch/memory/user_memory.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'id': project, 'content': '偏好简短回答 ' + project, 'confidence': .8, 'last_used_at': 1}))
    path = data / 'projects/p1/scratch/memory/user_memory.jsonl'
    original = path.read_bytes()
    result = read_context('recall', args('recall', query='简短回答'), tmp_path, 'p1')
    assert [h['id'] for h in result['hits']] == ['p1'] and path.read_bytes() == original
    with pytest.raises(ValueError, match='invalid_project_scope'):
        read_context('recall', args('recall', query='x'), tmp_path, None)


def test_history_reads_visible_windows_across_projects_without_project_binding(tmp_path, monkeypatch):
    prepare_data(tmp_path, monkeypatch)
    result = read_context('read_conversation_history', args('read_conversation_history', conversation_id='one', anchor_message_id='a1'), tmp_path, 'p1')
    assert [m['role'] for m in result['messages']] == ['user', 'assistant']
    assert 'PRIVATE' not in str(result)
    other = read_context('read_conversation_history', args('read_conversation_history', conversation_id='two', anchor_message_id='u2'), None, None)
    assert other['project_id'] == 'p2' and other['scope'] == 'all_projects'
    assert other['messages'][0]['content'] == 'OTHER PROJECT'
    with pytest.raises(ValueError, match='history_scope_mismatch'):
        read_context('read_conversation_history', args('read_conversation_history', conversation_id='unregistered', anchor_message_id='u2'), None, None)
    with pytest.raises(ValueError, match='history_anchor_missing'):
        read_context('read_conversation_history', args('read_conversation_history', conversation_id='one', anchor_message_id='absent'), tmp_path, 'p1')


def test_history_search_covers_all_projects_and_unbound_with_current_source_provenance(tmp_path, monkeypatch):
    from tlb_agent.rag.conversation_index import ConversationSemanticIndex
    data = prepare_data(tmp_path, monkeypatch)
    (data / 'memory/conversations-v1/lancedb').mkdir(parents=True)
    metadata = json.loads((data / 'conversations/_index.json').read_text())
    metadata.append({'id': 'unbound', 'title': '未绑定的主Agent对话', 'owner': 'main_agent'})
    (data / 'conversations/_index.json').write_text(json.dumps(metadata))
    (data / 'conversations/unbound.json').write_text(json.dumps([{'role': 'user', 'messageId': 'u3', 'content': '没有项目的历史原文'}]))
    calls = []
    def search(query, **kwargs):
        calls.append(kwargs)
        return [{'conversation_id': 'one', 'project_id': 'p1', 'start_message_id': 'u1', 'speaker': 'mixed', 'text': '后台查询'},
                {'conversation_id': 'two', 'project_id': 'stale-project', 'start_message_id': 'u2', 'speaker': 'user', 'text': 'OTHER PROJECT'},
                {'conversation_id': 'unbound', 'project_id': '', 'start_message_id': 'u3', 'speaker': 'user', 'text': '旧摘要'}]
    monkeypatch.setattr(ConversationSemanticIndex, 'get', lambda *_: SimpleNamespace(search=search))
    result = read_context('search_conversation_history', args('search_conversation_history', query='后台'), None, None)
    assert calls == [{'k': 3, 'project_scope': None}]
    assert [h['conversation_id'] for h in result['hits']] == ['one', 'two', 'unbound']
    assert [h['project_id'] for h in result['hits']] == ['p1', 'p2', None]
    assert result['scope'] == 'all_projects' and result['includes_unbound']
    assert result['hits'][0]['text'] == '之前决定独立后台查询'
    (data / 'conversations/one.json').unlink()
    assert [h['conversation_id'] for h in read_context('search_conversation_history', args('search_conversation_history', query='后台'), None, None)['hits']] == ['two', 'unbound']
    unbound = read_context('read_conversation_history', args('read_conversation_history', conversation_id='unbound', anchor_message_id='u3'), None, None)
    assert unbound['project_id'] is None and unbound['owner'] == 'main_agent'
    assert unbound['messages'][0]['content'] == '没有项目的历史原文'


def test_missing_indexes_fail_without_creating_or_building_them(tmp_path, monkeypatch):
    data = prepare_data(tmp_path, monkeypatch)
    for name in ('search_workspace_semantic', 'search_conversation_history'):
        with pytest.raises(ValueError, match='index_unavailable'):
            read_context(name, args(name, query='x'), tmp_path, 'p1')
    assert not (data / 'memory').exists() and not (data / 'projects').exists()


def test_workspace_search_cannot_start_sync_or_return_protected_or_outside_paths(tmp_path, monkeypatch):
    from tlb_agent.rag.store import WorkspaceSemanticIndex
    data = prepare_data(tmp_path, monkeypatch)
    (data / 'projects/p1/retrieval/vector-v2/lancedb').mkdir(parents=True)
    (tmp_path / 'README.md').write_text('project')
    (tmp_path / '.env').write_text('SECRET')
    calls = []
    def search(query, **kwargs):
        calls.append(kwargs)
        return [{'path': p, 'text': p} for p in ('README.md', '.env', '../outside')]
    monkeypatch.setattr(WorkspaceSemanticIndex, 'for_project', lambda pid: SimpleNamespace(search=search))
    result = read_context('search_workspace_semantic', args('search_workspace_semantic', query='x'), tmp_path, 'p1')
    assert calls == [{'k': 3, 'background_sync': False}]
    assert [h['path'] for h in result['hits']] == [str(tmp_path / 'README.md')]
    assert result['verify_source']


def test_parent_requires_owned_search_without_host_scope_and_keeps_global_results_on_project_switch(tmp_path, monkeypatch):
    async def exercise():
        from tlb_agent.voice.tool_tasks import QueryScope
        def unavailable():
            raise AssertionError('Global history must not depend on Host or current project')
        monkeypatch.setattr(read_tools, 'resolve_scope', unavailable)
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path / 'data')))
        manager = service.tool_tasks
        manager.open('session', 'companion-control')
        manager.begin_turn('session', 'companion-control', 'turn', 1)
        req = DialogueRequest(request_id='turn', window_id='companion-control', session_id='session', turn_revision=1,
                              messages=[{'role': 'user', 'content': '之前说过什么'}])
        tools = read_tools.VoiceReadTools(req, service)
        read = {'conversation_id': 'one', 'anchor_message_id': 'u1'}
        assert (await tools.invoke('read_conversation_history', read, 'unowned'))['error'] == 'history_search_required'
        calls = []
        async def worker(name, values, root, settings, **kwargs):
            calls.append((name, root, kwargs))
            return json.dumps({'ok': True, 'data': {'hits': [{'conversation_id': 'one', 'start_message_id': 'u1'}]}})
        monkeypatch.setattr(read_tools, 'run_worker', worker)
        result = await tools.invoke('search_conversation_history', {'query': '之前'}, 'search')
        assert result['status'] == 'succeeded'
        assert (await tools.invoke('read_conversation_history', read, 'owned'))['status'] == 'succeeded'
        assert all(root is None and options == {} for _, root, options in calls)
        manager.bind_scope('session', 'companion-control', 'turn', 1, QueryScope(2, 'p2', (str(tmp_path),)))
        assert (await tools.invoke('read_conversation_history', read, 'switched'))['status'] == 'succeeded'
        assert len(calls) == 3
        manager.open('other-session', 'companion-control')
        manager.begin_turn('other-session', 'companion-control', 'other-turn', 1)
        other = read_tools.VoiceReadTools(req.model_copy(update={'session_id': 'other-session', 'request_id': 'other-turn'}), service)
        assert (await other.invoke('read_conversation_history', read, 'not-owned'))['error'] == 'history_search_required'
        job = manager._job(tools.current(), result['tool_task_id'])
        job.finished_at -= 1000
        assert (await tools.invoke('read_conversation_history', read, 'expired'))['error'] == 'history_search_required'
        await service.shutdown()
    asyncio.run(exercise())


def test_real_memory_and_calculator_workers_need_no_host_or_model_keys(tmp_path, monkeypatch):
    async def exercise():
        data = prepare_data(tmp_path, monkeypatch)
        path = data / 'projects/p1/scratch/memory/user_memory.jsonl'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'content': '偏好简短回答', 'confidence': .8, 'last_used_at': 1}))
        settings = AgentSettings(tlb_app_data_dir=str(data))
        result = json.loads(await read_tools.run_worker('recall', args('recall', query='简短'), str(tmp_path), settings, project_id='p1'))
        assert result['ok'] and result['data']['hits']
        value = json.loads(await read_tools.run_worker('calculator', args('calculator', expression='(3+4)*2'), None, settings))
        assert value['data']['value'] == 14
    asyncio.run(exercise())


def test_registered_offline_knowledge_only_and_no_arbitrary_archive_file_access(tmp_path, monkeypatch):
    from tlb_agent.rag.zim_library import ZimLibrary
    monkeypatch.setenv('TRILOBITE_DATA_DIR', str(tmp_path))
    calls = []
    def get_text(book, path, **kwargs):
        calls.append((book, path, kwargs))
        return '离线背景知识'
    library = SimpleNamespace(
        get_book=lambda book: object() if book == 'registered' else None,
        search=lambda query, **kwargs: [{'book_id': 'registered', 'path': 'A/page', 'title': '文章', 'snippet': '背景'}],
        get_entry_text=get_text,
    )
    monkeypatch.setattr(ZimLibrary, 'get', lambda: library)
    result = read_context('search_local_kb', args('search_local_kb', query='背景'), None, None)
    assert result['hits'][0]['book_id'] == 'registered'
    value = read_context('read_local_kb_article', args('read_local_kb_article', book_id='registered', path='A/page'), None, None)
    assert value['content'] == '离线背景知识' and calls[0][2] == {'max_chars': 2500}
    with pytest.raises(ValueError, match='knowledge_unavailable'):
        read_context('read_local_kb_article', args('read_local_kb_article', book_id='/etc/passwd', path='A/page'), None, None)
    assert len(calls) == 1


def test_host_config_stays_in_parent_and_refreshes_without_file_scope(tmp_path, monkeypatch):
    async def exercise():
        from tlb_agent.core import host_client
        def unavailable():
            raise AssertionError('Application perception must not require file scope')
        monkeypatch.setattr(read_tools, 'resolve_scope', unavailable)
        service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path / 'data')))
        service.tool_tasks.open('session', 'companion-control')
        service.tool_tasks.begin_turn('session', 'companion-control', 'turn', 1)
        req = DialogueRequest(request_id='turn', window_id='companion-control', session_id='session', turn_revision=1,
                              messages=[{'role': 'user', 'content': '当前项目'}])
        tools = read_tools.VoiceReadTools(req, service)
        calls = []
        def config(**kwargs):
            calls.append(kwargs)
            return {'environment': {'projectId': 'p1', 'workspacePath': str(tmp_path)}}
        monkeypatch.setattr(host_client, 'get_app_config', config)
        result = await tools.invoke('get_app_config', {}, 'config')
        assert result['status'] == 'succeeded' and 'p1' in result['result']
        assert calls == [{'timeout': 2}]
        monkeypatch.setattr(host_client, 'get_app_config', lambda **_: {'environment': {'projectId': 'other', 'workspacePath': str(tmp_path)}})
        refreshed = await tools.invoke('query_status', {'tool_task_id': result['tool_task_id']}, 'refresh')
        assert 'other' in refreshed['result']
        assert all(r.get('requires_refresh') and r['result'] is None for r in await tools.receipts())
        await service.shutdown()
    asyncio.run(exercise())


def test_real_index_mixed_windows_and_large_tool_records_are_readable_globally(tmp_path, monkeypatch):
    from dataclasses import asdict
    from tlb_agent.rag.conversation_index import ConversationSemanticIndex, ConversationRecord, chunk_conversation
    data = prepare_data(tmp_path, monkeypatch)
    (data / 'memory/conversations-v1/lancedb').mkdir(parents=True)
    source = data / 'conversations/one.json'
    messages = json.loads(source.read_text())
    messages.append({'role': 'tool', 'content': 'x' * (2 * 1024 * 1024 + 1000)})
    source.write_text(json.dumps(messages))
    record = ConversationRecord(conversation_id='one', title='原始片段', project_id='p1', archived=False, messages=messages)
    hit = asdict(chunk_conversation(record)[0])
    assert hit['speaker'] == 'mixed'
    monkeypatch.setattr(ConversationSemanticIndex, 'get', lambda *_: SimpleNamespace(search=lambda *_args, **_kwargs: [hit]))
    result = read_context('search_conversation_history', args('search_conversation_history', query='后台查询'), None, None)
    assert result['hits'][0]['conversation_id'] == 'one' and not result['partial']
    window = read_context('read_conversation_history', args('read_conversation_history', conversation_id='one', anchor_message_id='u1'), None, None)
    assert [m['role'] for m in window['messages']] == ['user', 'assistant']
    assert len(json.dumps(window)) < 10000
    from tlb_agent.voice.context_queries import HISTORY_SOURCE_BYTES
    with source.open('wb') as stream:
        stream.truncate(HISTORY_SOURCE_BYTES + 1)
    result = read_context('search_conversation_history', args('search_conversation_history', query='后台查询'), None, None)
    assert not result['hits'] and result['partial'] and result['skipped_candidates'] == {'source_too_large': 1}
