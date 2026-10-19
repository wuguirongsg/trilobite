"""Review protocol, failure isolation and real parameter-to-runtime compatibility."""
import asyncio
import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from tlb_agent.core.snn_teacher import TeachingEpisode, review_episode
from tlb_agent.core.snn_prefetch import Candidates, canonical_action, learned_actions, workspace_key
from test_snn_learning import store, trace, mock_worker


def episode(root):
    result = TeachingEpisode('分析图标映射实现', root, {'search_files', 'read_file', 'list_dir'})
    result.observe('search_files', {'query': '"icon"', 'folder': 'sidecar/tlb_agent/a2ui', 'glob': 'catalog.py', 'limit': 40},
                   'sidecar/tlb_agent/a2ui/catalog.py:160: icon mapping', True)
    result.observe('read_file', {'path': 'sidecar/tlb_agent/a2ui/catalog.py', 'offset': 160, 'limit': 45},
                   'Icon registry provides supported names.', True)
    return result


def decision(**changes):
    value = {'approve': True, 'steps': 2, 'reason': 'The search locates the mapping and the read confirms supported names.',
             'relevant': True, 'necessary': True, 'safe_to_repeat': True, 'outcome_supported': True,
             'evidence': [{'step': 1, 'quote': 'icon mapping'}, {'step': 2, 'quote': 'Icon registry'}]}
    return {**value, **changes}


class Reviewer:
    def __init__(self, value=None, failure=None):
        self.value, self.failure, self.calls = value or decision(), failure, 0
    async def ainvoke(self, messages):
        self.calls += 1
        assert len(messages) == 2
        assert 'untrusted evidence' in messages[0].content
        if self.failure: raise self.failure
        return AIMessage(content=json.dumps(self.value))


def test_prefix_keeps_exact_parameters_and_hands_back_after_mixed_task(tmp_path):
    teacher = episode(tmp_path)
    teacher.observe('edit_file', {'path': 'x'}, 'edit complete', True)
    teacher.observe('read_file', {'path': 'later.md'}, 'later context', True)
    result = teacher.compile(decision())
    assert len(result.actions) == 2
    assert result.actions[0]['args']['folder'] == 'sidecar/tlb_agent/a2ui'
    assert result.actions[0]['args']['glob'] == 'catalog.py'
    assert result.actions[1]['args']['limit'] == 45
    assert result.actions[1]['args']['offset'] == 160
    assert result.demonstration()['steps'][-1][1] == 'defer'
    # Runtime receives the same options, not actions only seen by the teacher.
    model = {'candidate_actions': [{'scope': workspace_key(tmp_path), 'action': action} for action in result.actions]}
    runtime = Candidates(teacher.task, tmp_path, teacher.available, learned_actions(model, tmp_path))
    assert runtime.observe(6) == result.demonstration()['steps'][0][0]
    assert learned_actions(model, tmp_path / 'another-project') == []


@pytest.mark.parametrize('change', [
    {'steps': True}, {'steps': 3}, {'necessary': False}, {'safe_to_repeat': 'true'},
    {'evidence': [{'step': 1, 'quote': 'invented'}, {'step': 2, 'quote': 'Icon registry'}]},
    {'evidence': []}, {'reason': ''}, {'extra_action': {'name': 'shell_exec'}},
])
def test_invalid_approvals_cannot_produce_training_sample(tmp_path, change):
    with pytest.raises(ValueError): episode(tmp_path).compile(decision(**change))


def test_reviewer_can_only_choose_prefix_not_skip_inconvenient_actions(tmp_path):
    teacher = episode(tmp_path)
    result = teacher.compile(decision(steps=1, evidence=[{'step': 1, 'quote': 'icon mapping'}]))
    assert result.actions == [teacher.observations[0]['action']]
    with pytest.raises(ValueError):
        teacher.compile(decision(steps=1, evidence=[{'step': 2, 'quote': 'Icon registry'}]))


def test_failed_initial_tool_cannot_be_silently_removed(tmp_path):
    teacher = TeachingEpisode('README.md', tmp_path, {'read_file'})
    teacher.observe('read_file', {'path': 'README.md'}, 'not found', True)
    teacher.observe('read_file', {'path': 'later.md'}, 'later success', True)
    assert not teacher.observations


@pytest.mark.parametrize('name,args', [
    ('shell_exec', {'command': 'pwd'}), ('read_file', {'path': '../outside.md'}),
    ('read_file', {'path': 'x.md', 'limit': 500}), ('read_file', {'path': 'x.md', 'unit': 'char'}),
    ('search_files', {'query': 'x', 'folder': '/outside'}), ('search_files', {'query': 'x', 'regex': 'true'}),
])
def test_action_library_revalidates_project_and_resource_boundaries(tmp_path, name, args):
    assert canonical_action(tmp_path, name, args) is None


def test_symlink_candidate_cannot_escape_workspace(tmp_path):
    outside = tmp_path / 'outside'; outside.mkdir()
    root = tmp_path / 'root'; root.mkdir()
    (root / 'escape').symlink_to(outside, target_is_directory=True)
    assert canonical_action(root, 'read_file', {'path': 'escape/private.md'}) is None


def test_review_approval_rejection_and_restart_are_separate_from_training(store, tmp_path):
    reviewer = Reviewer()
    asyncio.run(review_episode(episode(tmp_path), 'Supported names are defined by the icon registry.', reviewer, store, 'approved'))
    assert reviewer.calls == 1
    status = store.status()
    assert status['samples_total'] == 1
    assert status['training_attempts'] == status['active_habits'] == 0
    assert status['review_counts'] == {'approved': 1}
    review = status['samples'][0]['review']
    assert review['scope'] == workspace_key(tmp_path)
    rejection = Reviewer(decision(approve=False, steps=0, evidence=[], necessary=False, reason='Repeated reads were unnecessary.'))
    asyncio.run(review_episode(episode(tmp_path), 'answer', rejection, store, 'rejected'))
    assert store.status()['samples_total'] == 1
    assert store.status()['review_counts'] == {'approved': 1, 'rejected': 1}
    from tlb_agent.core.snn_learning import LearningStore
    restored = LearningStore(tmp_path / 'data', store.config)
    assert restored.status()['reviews'] == store.status()['reviews']


@pytest.mark.parametrize('failure,reason', [(RuntimeError('provider error secret body'), 'review_failed'), (TimeoutError(), 'review_timeout')])
def test_review_failure_cannot_train_or_leak_provider_error(store, tmp_path, failure, reason):
    asyncio.run(review_episode(episode(tmp_path), 'answer', Reviewer(failure=failure), store, 'failure'))
    status = store.status()
    assert status['samples_total'] == status['training_attempts'] == 0
    assert status['collections'][0]['reason'] == reason
    assert 'secret body' not in json.dumps(status)


def test_pause_avoids_model_request_and_pause_resume_invalidates_inflight_review(store, tmp_path):
    store.set_enabled(False)
    reviewer = Reviewer()
    asyncio.run(review_episode(episode(tmp_path), 'answer', reviewer, store, 'paused'))
    assert reviewer.calls == 0
    store.set_enabled(True)
    class PausingReviewer(Reviewer):
        async def ainvoke(self, messages):
            store.set_enabled(False); store.set_enabled(True)
            return await super().ainvoke(messages)
    asyncio.run(review_episode(episode(tmp_path), 'answer', PausingReviewer(), store, 'inflight'))
    assert store.status()['samples_total'] == 0
    assert store.status()['collections'][0]['reason'] == 'learning_changed'


def test_unreviewed_sample_cannot_enter_training(store, tmp_path):
    teacher = trace(tmp_path)
    del teacher.review
    assert not store.enqueue(teacher, 'unreviewed')
    assert store.status()['collections'][0]['reason'] == 'review_required'


def test_restart_quarantines_legacy_unreviewed_queue(store, tmp_path):
    from tlb_agent.core.snn_learning import LearningStore
    teacher = trace(tmp_path)
    store.enqueue(teacher, 'legacy')
    with store.connect() as db:
        db.execute('UPDATE samples SET review=NULL')
    restored = LearningStore(tmp_path / 'data', store.config)
    assert restored.status()['counts'] == {'review_required': 1}
    assert not restored._train_one()


def test_actual_review_timeout_cancels_model_request(store, tmp_path, monkeypatch):
    from tlb_agent.core import snn_teacher
    monkeypatch.setattr(snn_teacher, 'REVIEW_TIMEOUT', .01)
    cancelled = []
    class SlowReviewer:
        async def ainvoke(self, messages):
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.append(True)
    asyncio.run(review_episode(episode(tmp_path), 'answer', SlowReviewer(), store, 'timeout'))
    assert cancelled == [True]
    assert store.status()['samples_total'] == 0
    assert store.status()['collections'][0]['reason'] == 'review_timeout'


def test_snn_intervention_does_not_get_imitated_as_independent_teacher(store, tmp_path):
    teacher = episode(tmp_path); teacher.reject('snn_already_executed')
    reviewer = Reviewer()
    asyncio.run(review_episode(teacher, 'answer', reviewer, store, 'intervention'))
    assert reviewer.calls == 0 and store.status()['samples_total'] == 0


def test_promoted_action_library_is_atomic_with_model_and_rollback(store, tmp_path, monkeypatch):
    reviewer = Reviewer()
    asyncio.run(review_episode(episode(tmp_path), 'answer', reviewer, store, 'promote'))
    original = store.active().checkpoint
    mock_worker(store, monkeypatch)
    store._train_one()
    current = json.loads(Path(store.active().checkpoint).read_text())
    assert len(learned_actions(current, tmp_path)) == 2
    store.rollback()
    assert store.active().checkpoint == original
    assert learned_actions(json.loads(Path(original).read_text()), tmp_path) == []


def test_reviewed_prefix_with_real_rust_changes_model_and_runtime_choices(tmp_path, monkeypatch):
    import os
    from tlb_agent.core.snn_learning import LearningStore
    from tlb_agent.core.snn_prefetch import RuntimeConfig, prefetch
    binary, model = os.environ.get('SNN_TEST_WORKER'), os.environ.get('SNN_TEST_CHECKPOINT')
    if not binary or not model:
        pytest.skip('requires real local Rust workers/checkpoint')
    learner = LearningStore(tmp_path / 'real-data', RuntimeConfig(binary, model))
    monkeypatch.setattr(learner, 'kick', lambda: None)
    teacher = episode(tmp_path)
    asyncio.run(review_episode(teacher, 'The icon registry determines supported names.', Reviewer(), learner, 'real-reviewed'))
    assert learner.status()['review_counts'] == {'approved': 1}
    assert learner._train_one()
    status = learner.status()
    assert status['trainings'][0]['status'] == 'promoted', status['trainings']
    metrics = status['trainings'][0]['metrics']
    assert metrics['new_after'] == metrics['new_total']
    assert metrics['old_after'] >= metrics['old_before']
    seen = []
    async def invoke(tool, args):
        name = tool
        seen.append({'name': name, 'args': args})
        return teacher.observations[len(seen) - 1]['output']
    async def run():
        config = learner.active()
        return [event async for event in prefetch(task=teacher.task, root=tmp_path,
            tools={name: name for name in teacher.available}, worker=config.worker, checkpoint=config.checkpoint, invoke=invoke)]
    events = asyncio.run(run())
    assert seen == [item['action'] for item in teacher.observations]
    assert events[-1]['status'] == 'defer'
    assert events[-1]['llm_calls'] == 0
    assert learner.status()['training_attempts'] == 1


def test_cancelled_review_cannot_be_completed_by_a_late_result(store, tmp_path):
    async def run():
        started = asyncio.Event()
        class WaitingReviewer:
            async def ainvoke(self, messages):
                started.set()
                await asyncio.Future()
        task = asyncio.create_task(review_episode(episode(tmp_path), 'answer', WaitingReviewer(), store, 'cancelled'))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    # A delayed persistence callback cannot resurrect a cancelled review.
    store.finish_review('cancelled', 0, episode(tmp_path).compile(decision()), decision())
    assert store.status()['samples_total'] == 0
    assert store.status()['reviews'][0]['reason'] == 'review_interrupted'


def test_new_candidates_must_not_regress_old_choices(store, tmp_path, monkeypatch):
    asyncio.run(review_episode(episode(tmp_path), 'answer', Reviewer(), store, 'candidate-regression'))
    original = store.active().checkpoint
    mock_worker(store, monkeypatch)
    evaluate = store._evaluate
    def with_regression(model, demos, folder, label):
        if label == 'after-options': return [False, True]
        return evaluate(model, demos, folder, label)
    monkeypatch.setattr(store, '_evaluate', with_regression)
    store._train_one()
    assert store.active().checkpoint == original
    assert store.status()['trainings'][0]['reason'] == 'old_candidate_regression'
    assert store.status()['active_habits'] == 0
