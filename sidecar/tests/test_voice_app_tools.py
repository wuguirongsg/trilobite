import asyncio
import json
import threading

import pytest

from tlb_agent.core import host_client
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import read_tools, app_tools
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService


def setup(tmp_path, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError('App tools must not require file scope or worker credentials')
    monkeypatch.setattr(read_tools, 'resolve_scope', forbidden)
    monkeypatch.setattr(read_tools, 'run_worker', forbidden)
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    service.tool_tasks.open('session', 'companion-control')
    service.tool_tasks.begin_turn('session', 'companion-control', 'turn', 1)
    req = DialogueRequest(request_id='turn', window_id='companion-control', session_id='session', turn_revision=1,
                          messages=[{'role': 'user', 'content': '打开设置'}])
    return service, req, read_tools.VoiceReadTools(req, service)


def receipt(identity, status='completed', code='ok'):
    return {'actionId': identity, 'status': status, 'code': code, 'summary': status, 'auditEventId': 'audit'}


async def finish(tools, name, values, call='call'):
    result = await tools.invoke(name, values, call)
    if result.get('status') in {'queued', 'running'}:
        job = tools.manager._job(tools.current(), result['tool_task_id'])
        await asyncio.wait([job.worker])
        result = tools.manager.snapshot(tools.req.session_id, tools.req.window_id, job.task_id)
    return result


def test_opening_voice_document_requires_matching_workspace_project(tmp_path, monkeypatch):
    async def exercise():
        from tlb_agent.voice.tool_tasks import QueryScope
        service, req, tools = setup(tmp_path, monkeypatch)
        tools.current().project_selected = True
        tools.current().scope = QueryScope(2, 'voice-project', (str(tmp_path),))
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {'ui': {'workspaceProjectId': 'other-project'}})
        posts = []
        monkeypatch.setattr(host_client, 'submit_app_action', lambda action, **_: posts.append(action))
        result = json.loads((await finish(tools, 'open_workspace_file', {'path': 'deck.pptx'}))['result'])
        assert result['error'] == 'workspace_project_mismatch'
        assert result['project_id'] == 'voice-project' and not posts
        await service.shutdown()
    asyncio.run(exercise())


def test_project_mismatch_is_not_submitted_and_can_open_after_navigation(tmp_path, monkeypatch):
    async def exercise():
        from tlb_agent.voice.tool_tasks import QueryScope
        service, req, tools = setup(tmp_path, monkeypatch)
        tools.current().project_selected = True
        tools.current().scope = QueryScope(2, 'voice-project', (str(tmp_path),))
        workspace = {'id': 'other-project'}
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {'ui': {'workspaceProjectId': workspace['id']}})
        posted = []
        monkeypatch.setattr(host_client, 'submit_app_action', lambda action, **_: posted.append(action) or receipt(action['id']))
        def unexpected_query(*args, **kwargs):
            raise AssertionError('No Host receipt exists for a preflight rejection')
        monkeypatch.setattr(host_client, 'get_app_action', unexpected_query)
        first = await finish(tools, 'open_workspace_file', {'path': 'deck.pptx'}, 'before-navigation')
        refreshed = await tools.invoke('query_status', {'tool_task_id': first['tool_task_id']}, 'check')
        data = json.loads(refreshed['result'])
        assert data['submission_status'] == 'not_submitted'
        assert data['error'] == 'workspace_project_mismatch' and not posted
        workspace['id'] = 'voice-project'  # Successful workspace navigation has changed Host state.
        opened = await finish(tools, 'open_workspace_file', {'path': 'deck.pptx'}, 'after-navigation')
        assert json.loads(opened['result'])['ok']
        assert len(posted) == 1 and posted[0]['projectId'] == 'voice-project'
        assert first['tool_task_id'] != opened['tool_task_id']
        await service.shutdown()
    asyncio.run(exercise())


def test_five_tools_bound_with_only_registered_targets_and_no_setting_writes():
    names = {s['function']['name'] for s in read_tools.tool_schemas()}
    assert names >= app_tools.APP_ACTIONS | app_tools.APP_READS
    for name, values in [('open_view', {'view': 'delete'}), ('open_settings_tab', {'tab': 'secret'}),
                         ('open_settings_tab', {'tab': 'llm', 'value': 'change'}),
                         ('open_workspace_file', {'path': 'x', 'project_id': 'other'}),
                         ('open_workspace_file', {'path': 'x', 'line': 0})]:
        with pytest.raises(ValueError):
            read_tools.ARGUMENTS[name].model_validate(values)


def test_app_perception_and_settings_work_without_selected_project(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {'ui': {'view': 'settings', 'workspaceProjectId': None}})
        monkeypatch.setattr(host_client, 'get_app_config', lambda **_: {'environment': {'projectId': '', 'workspacePath': ''}})
        posts = []
        def post(action, **kwargs):
            posts.append(action)
            assert kwargs == {'timeout': app_tools.ACTION_TIMEOUT}
            return receipt(action['id'])
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        for name in app_tools.APP_READS:
            assert (await finish(tools, name, {}, name))['status'] == 'succeeded'
        result = await finish(tools, 'open_settings_tab', {'tab': 'llm'}, 'settings')
        data = json.loads(result['result'])
        assert data['ok'] and data['receipt']['status'] == 'completed'
        assert posts[0]['actionType'] == 'settings.open_tab' and 'projectId' not in posts[0]
        assert posts[0]['origin'] == 'user_delegated' and posts[0]['sessionId'] == 'voice:session'
        assert not tools.current().scope.project_id
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize('status,code', [('needs_user', 'dirty_document'), ('rejected', 'stale_context'),
                                       ('failed', 'not_found'), ('expired', 'timeout')])
def test_actual_receipt_prevents_false_navigation_success(tmp_path, monkeypatch, status, code):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(host_client, 'submit_app_action', lambda action, **_: receipt(action['id'], status, code))
        result = await finish(tools, 'open_view', {'view': 'projects'})
        data = json.loads(result['result'])
        assert not data['ok'] and data['receipt']['status'] == status and data['receipt']['code'] == code
        await service.shutdown()
    asyncio.run(exercise())


def test_document_control_remounts_document_view_before_retrying(tmp_path, monkeypatch):
    """文档视图没挂载时（用户停在对话页），翻页要先拉起文档视图再重试。"""
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {
            'ui': {'view': 'agent', 'currentFile': 'output/deck.pptx', 'workspaceProjectId': 'p1'}})
        monkeypatch.setattr(app_tools, 'DOCUMENT_REMOUNT_WAIT', 0)
        submitted = []
        receipts = {}

        def post(action, **_kwargs):
            submitted.append(action)
            mounted = action['actionType'] != 'document.control' or any(
                a['actionType'] == 'workspace.open_file' for a in submitted[:-1])
            value = receipt(action['id'], 'completed' if mounted else 'rejected', 'ok' if mounted else 'not_found')
            receipts[action['id']] = value
            return value

        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipts[identity])
        result = await finish(tools, 'document_control', {'action': 'next'}, 'doc')
        data = json.loads(result['result'])
        assert data['ok'] and data['receipt']['status'] == 'completed'
        assert [a['actionType'] for a in submitted] == [
            'document.control', 'workspace.open_file', 'document.control']
        assert submitted[1]['args'] == {'path': 'output/deck.pptx'}
        refreshed = await tools.invoke('query_status', {'tool_task_id': result['tool_task_id']}, 'verify')
        assert json.loads(refreshed['result'])['ok']
        await service.shutdown()
    asyncio.run(exercise())


@pytest.mark.parametrize('path', ['/etc/passwd', '../README.md', 'a/../README.md', 'C:\\secret', './README.md', 'a//b'])
def test_file_navigation_rejects_bad_paths_without_posting(tmp_path, monkeypatch, path):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        def post(*_args, **_kwargs):
            raise AssertionError('Must not submit a bad file action')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        result = await finish(tools, 'open_workspace_file', {'path': path})
        assert result['status'] == 'failed' and result['error_code'] == 'path_outside_scope'
        await service.shutdown()
    asyncio.run(exercise())


def test_file_navigation_pins_actual_ui_project_and_no_project_fails_closed(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {'activeProject': {'id': 'legacy-vault'}, 'ui': {'workspaceProjectId': 'selected-project'}})
        posts = []
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'])
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        result = await finish(tools, 'open_workspace_file', {'path': 'README.md', 'line': 5}, 'open')
        assert json.loads(result['result'])['ok'] and posts[0]['projectId'] == 'selected-project'
        assert posts[0]['args'] == {'path': 'README.md', 'line': 5}
        monkeypatch.setattr(host_client, 'get_app_state', lambda **_: {'ui': {'workspaceProjectId': None}})
        result = await finish(tools, 'open_workspace_file', {'path': 'other.md'}, 'no-project')
        assert result['status'] == 'failed' and result['error_code'] == 'workspace_unavailable' and len(posts) == 1
        await service.shutdown()
    asyncio.run(exercise())


def test_same_navigation_new_call_id_or_reason_does_not_repeat_post(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'])
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity))
        first = await finish(tools, 'open_view', {'view': 'settings'}, 'first')
        second = await finish(tools, 'open_view', {'view': 'settings', 'reason': '重复确认'}, 'different')
        assert first['tool_task_id'] == second['tool_task_id'] and len(posts) == 1
        assert posts[0]['idempotencyKey'] == 'voice-app:' + posts[0]['id']
        await service.shutdown()
    asyncio.run(exercise())


def test_completed_relative_slide_steps_are_new_actions_but_same_call_is_not_replayed(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'])
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity))
        try:
            first = await finish(tools, 'document_control', {'action': 'next'}, 'page-2')
            second = await finish(tools, 'document_control', {'action': 'next'}, 'page-3')
            repeated = await finish(tools, 'document_control', {'action': 'next'}, 'page-3')
            assert len(posts) == 2 and posts[0]['id'] != posts[1]['id']
            assert first['tool_task_id'] != second['tool_task_id'] == repeated['tool_task_id']
        finally:
            await service.shutdown()
    asyncio.run(exercise())


def test_unconfirmed_relative_step_cannot_be_resubmitted_as_a_new_intent(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []
        def post(action, **_):
            posts.append(action)
            raise TimeoutError('response lost')
        def unknown(*args, **kwargs): raise TimeoutError('receipt unavailable')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', unknown)
        try:
            first = await finish(tools, 'document_control', {'action': 'next'}, 'first')
            second = await tools.invoke('document_control', {'action': 'next'}, 'different')
            assert json.loads(first['result'])['submission_status'] == 'unknown'
            assert second['error'] == 'navigation_not_confirmed' and len(posts) == 1
            assert second['previous_tool_task_id'] == first['tool_task_id']
        finally:
            await service.shutdown()
    asyncio.run(exercise())


def test_lost_post_response_queries_receipt_instead_of_retrying(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts, stored = [], {}
        def post(action, **_):
            posts.append(action)
            stored[action['id']] = receipt(action['id'])
            raise RuntimeError('lost response')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: stored[identity])
        result = await finish(tools, 'open_view', {'view': 'settings'})
        assert json.loads(result['result'])['ok'] and len(posts) == 1
        await service.shutdown()
    asyncio.run(exercise())


def test_barge_in_preserves_pending_action_and_status_and_cancel_never_resubmit(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []
        done = threading.Event()
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'], 'accepted')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity, 'completed' if done.is_set() else 'accepted'))
        first = await tools.invoke('open_view', {'view': 'projects'}, 'first')
        assert first['status'] == 'running'
        service.tool_tasks.interrupt('session', 'companion-control', 2)
        service.tool_tasks.begin_turn('session', 'companion-control', 'new', 3)
        new_req = req.model_copy(update={'request_id': 'new', 'turn_revision': 3})
        new_tools = read_tools.VoiceReadTools(new_req, service)
        reused = await new_tools.invoke('open_view', {'view': 'projects'}, 'new-call')
        assert reused['tool_task_id'] == first['tool_task_id'] and len(posts) == 1
        cancelled = await new_tools.invoke('cancel_query', {'tool_task_id': first['tool_task_id']}, 'cancel')
        assert not cancelled['cancel_supported']
        done.set()
        job = service.tool_tasks._job(new_tools.current(), first['tool_task_id'])
        await asyncio.wait([job.worker])
        result = await new_tools.invoke('query_status', {'tool_task_id': job.task_id}, 'status')
        assert json.loads(result['result'])['ok'] and len(posts) == 1
        await service.shutdown()
    asyncio.run(exercise())


def test_stale_generation_after_file_snapshot_cannot_submit_new_navigation(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        def state(**_):
            service.tool_tasks.interrupt('session', 'companion-control', 2)
            return {'ui': {'workspaceProjectId': 'project'}}
        def post(*_args, **_kwargs):
            raise AssertionError('Superseded generation cannot start navigation')
        monkeypatch.setattr(host_client, 'get_app_state', state)
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        result = await tools.invoke('open_workspace_file', {'path': 'README.md'}, 'open')
        assert result['status'] == 'failed' and result['error_code'] == 'stale_turn'
        await service.shutdown()
    asyncio.run(exercise())


def test_accepted_pending_or_unknown_submission_is_not_completion_and_never_reposted(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []
        monkeypatch.setattr(app_tools, 'POLL_SECONDS', 0)
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'], 'accepted')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity, 'accepted'))
        result = await finish(tools, 'open_view', {'view': 'projects'}, 'open')
        body = json.loads(result['result'])
        assert not body['ok'] and body['receipt']['status'] == 'accepted'
        service.tool_tasks.interrupt('session', 'companion-control', 2)
        service.tool_tasks.begin_turn('session', 'companion-control', 'new', 3)
        adapter = read_tools.VoiceReadTools(req.model_copy(update={'request_id': 'new', 'turn_revision': 3}), service)
        assert (await adapter.invoke('open_view', {'view': 'projects'}, 'repeated'))['tool_task_id'] == result['tool_task_id']
        assert len(posts) == 1
        def unavailable(*_args, **_kwargs):
            raise RuntimeError('Host unavailable')
        monkeypatch.setattr(host_client, 'get_app_action', unavailable)
        refreshed = await adapter.invoke('query_status', {'tool_task_id': result['tool_task_id']}, 'status')
        body = json.loads(refreshed['result'])
        assert body['submission_status'] == 'unknown' and body['do_not_resubmit']
        await service.shutdown()
    asyncio.run(exercise())


def test_cancelled_host_io_is_owned_until_thread_finishes():
    async def exercise():
        started, finish = threading.Event(), threading.Event()
        def io(**_):
            started.set()
            finish.wait(2)
            return {'ok': True}
        task = asyncio.create_task(app_tools.host_call(io))
        while not started.is_set():
            await asyncio.sleep(.005)
        task.cancel()
        await asyncio.sleep(.01)
        task.cancel()
        assert not task.done()
        finish.set()
        result = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result[0], asyncio.CancelledError)
    asyncio.run(exercise())


def test_refreshed_completed_receipt_allows_a_later_explicit_navigation(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        monkeypatch.setattr(app_tools, 'POLL_SECONDS', 0)
        posts = []
        def post(action, **_):
            posts.append(action)
            return receipt(action['id'], 'accepted')
        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity, 'completed'))
        first = await finish(tools, 'open_view', {'view': 'projects'}, 'first')
        await tools.invoke('query_status', {'tool_task_id': first['tool_task_id']}, 'refresh')
        service.tool_tasks.interrupt('session', 'companion-control', 2)
        service.tool_tasks.begin_turn('session', 'companion-control', 'new', 3)
        adapter = read_tools.VoiceReadTools(req.model_copy(update={'request_id': 'new', 'turn_revision': 3}), service)
        second = await finish(adapter, 'open_view', {'view': 'projects'}, 'again')
        assert second['tool_task_id'] != first['tool_task_id'] and len(posts) == 2
        assert posts[0]['idempotencyKey'] != posts[1]['idempotencyKey']
        await service.shutdown()
    asyncio.run(exercise())



def test_agent_tools_bind_and_only_accept_the_voice_subset():
    names = {s['function']['name'] for s in read_tools.tool_schemas()}
    assert {'agent_control', 'agent_submit'} <= names
    # 语音只开放切会话；模型、档位、附件、草稿都属于精细编辑，必须在校验层就被拒，
    # 而不是等在 Host 那边报未知字段。
    for values in [{'action': 'set_model', 'conversation_id': 'c1'},
                   {'action': 'select_conversation'},
                   {'action': 'select_conversation', 'conversation_id': 'c1', 'model': 'x'}]:
        with pytest.raises(ValueError):
            read_tools.ARGUMENTS['agent_control'].model_validate(values)
    with pytest.raises(ValueError):
        read_tools.ARGUMENTS['agent_submit'].model_validate({'text': ''})


def test_agent_actions_build_their_action_types(tmp_path, monkeypatch):
    async def exercise():
        service, req, tools = setup(tmp_path, monkeypatch)
        posts = []

        def post(action, **kwargs):
            posts.append(action)
            return receipt(action['id'])

        monkeypatch.setattr(host_client, 'submit_app_action', post)
        monkeypatch.setattr(host_client, 'get_app_action', lambda identity, **_: receipt(identity))

        selected = await finish(tools, 'agent_control',
                                {'action': 'select_conversation', 'conversation_id': 'conv-1'}, 'ctl')
        assert json.loads(selected['result'])['ok']
        assert posts[0]['actionType'] == 'agent.control'
        assert posts[0]['args'] == {'action': 'select_conversation', 'conversation_id': 'conv-1'}
        assert posts[0]['sessionId'] == 'voice:session'

        submitted = await finish(tools, 'agent_submit', {'text': '  问一下进度  '}, 'sub')
        assert json.loads(submitted['result'])['ok']
        assert posts[1]['actionType'] == 'agent.submit'
        # 不带 conversation_id 就不传这个键：由界面落到当前选中会话，
        # 传空串反而会让 Host 判成非法参数。
        assert posts[1]['args'] == {'text': '问一下进度'}
        await service.shutdown()

    asyncio.run(exercise())
