"""Persistent, versioned human decisions; waiting never holds a model turn."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_goal_policy import DEFAULT_POLICY, GoalPolicyStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_goal_decisions (
 decision_id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL,
 goal_id TEXT NOT NULL, phase_id TEXT NOT NULL, node_id TEXT, task_id TEXT,
 run_id TEXT NOT NULL, policy_version INTEGER NOT NULL,
 status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
 reason TEXT NOT NULL, action_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
 benefit TEXT NOT NULL, verification TEXT NOT NULL, rollback TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', expires_at REAL NOT NULL,
 created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS companion_goal_decision_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT NOT NULL,
 action TEXT NOT NULL, actor TEXT NOT NULL, detail_json TEXT NOT NULL, created_at REAL NOT NULL
);
"""


class ChangeProposal(BaseModel):
    """Authored explanation, never an execution capability or a tool receipt."""
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=200)
    problem: str = Field(min_length=1, max_length=4000)
    evidence: list[str] = Field(min_length=1, max_length=20)
    change: str = Field(min_length=1, max_length=8000)
    benefit: str = Field(min_length=1, max_length=2000)
    verification: str = Field(min_length=1, max_length=4000)
    rollback: str = Field(min_length=1, max_length=2000)
    targeted_tests: list[str] = Field(default_factory=list, max_length=12,
        description='Existing repository test file paths; never shell commands. Host freezes these from parent version.')

    @field_validator('title', 'problem', 'change', 'benefit', 'verification', 'rollback')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('proposal_field_required')
        return value.strip()

    @field_validator('evidence', 'targeted_tests')
    @classmethod
    def references(cls, values):
        if any(not x.strip() or len(x) > 1000 for x in values):
            raise ValueError('invalid_proposal_reference')
        return values


class GoalDecisionStore:
    def __init__(self, db_path):
        self.policies = GoalPolicyStore(db_path)
        self.goals = self.policies.goals
        with self.goals.connect() as conn:
            conn.executescript(_SCHEMA)
            if 'proposal_json' not in {r[1] for r in conn.execute('PRAGMA table_info(companion_goal_decisions)')}:
                conn.execute("ALTER TABLE companion_goal_decisions ADD COLUMN proposal_json TEXT NOT NULL DEFAULT '{}'")
            if 'goal_statement' not in {r[1] for r in conn.execute('PRAGMA table_info(companion_goal_decisions)')}:
                conn.execute("ALTER TABLE companion_goal_decisions ADD COLUMN goal_statement TEXT NOT NULL DEFAULT ''")
            for row in conn.execute("SELECT decision_id,goal_id,phase_id FROM companion_goal_decisions WHERE goal_statement='' ").fetchall():
                archived = conn.execute('SELECT snapshot_json FROM companion_goal_phases WHERE phase_id=?', (row['phase_id'],)).fetchone()
                snapshot = json.loads(archived[0]) if archived else {}
                statement = snapshot.get('goal', {}).get('statement')
                if not statement:
                    goal = conn.execute('SELECT statement,phase_id FROM companion_goals WHERE goal_id=?', (row['goal_id'],)).fetchone()
                    statement = goal['statement'] if goal and goal['phase_id'] == row['phase_id'] else '历史目标（原文未保存）'
                conn.execute('UPDATE companion_goal_decisions SET goal_statement=? WHERE decision_id=?', (statement, row['decision_id']))

    @staticmethod
    def _decode(row):
        if row is None:
            raise ValueError('goal_decision_not_found')
        data = dict(row)
        data['action'] = json.loads(data.pop('action_json'))
        data['evidence'] = json.loads(data.pop('evidence_json'))
        data['proposal'] = json.loads(data.pop('proposal_json', '{}'))
        data['proposal_complete'] = bool(data['proposal'])
        data['review_kind'] = 'execution' if data['action'].get('supported') else 'plan'
        return data

    @staticmethod
    def _event(conn, decision_id, action, detail, actor='human_host'):
        conn.execute('INSERT INTO companion_goal_decision_events(decision_id,action,actor,detail_json,created_at) VALUES (?,?,?,?,?)',
                     (decision_id, action, actor, json.dumps(detail, ensure_ascii=False), time.time()))

    def propose(self, scope, receipt):
        now = time.time()
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            goal = conn.execute('SELECT * FROM companion_goals WHERE goal_id=? AND phase_id=? AND status=\'active\'',
                                (scope.goal_id, scope.phase_id)).fetchone()
            if goal is None:
                raise ValueError('goal_phase_inactive')
            prior = conn.execute('SELECT * FROM companion_goal_decisions WHERE fingerprint=?', (receipt['fingerprint'],)).fetchone()
            node = conn.execute('SELECT * FROM companion_goal_nodes WHERE node_id=? AND phase_id=?', (scope.node_id, scope.phase_id)).fetchone()
            if prior is None:
                did = str(uuid.uuid4())
                conn.execute('INSERT INTO companion_goal_decisions(decision_id,fingerprint,goal_id,phase_id,node_id,task_id,run_id,'
                             'policy_version,status,reason,action_json,evidence_json,benefit,verification,rollback,expires_at,created_at,updated_at) '
                             'VALUES (?,?,?,?,?,?,?,?,\'draft\',?,?,?,?,?,?,?,?,?)',
                             (did, receipt['fingerprint'], scope.goal_id, scope.phase_id, scope.node_id, scope.task_id, scope.run_id,
                              receipt['policy_version'], receipt['reason'], json.dumps(receipt['action'], ensure_ascii=False),
                              node['evidence_json'] if node else '[]',
                              '推进子目标：' + node['title'] if node else '',
                              node['success_signal'] if node else '',
                              '仅批准这次工具及参数；未包含发布、启用或重启。受管文本写入前宿主会保存原文件副本；回退需另行执行。外部副作用不能靠 Git 撤销。'
                              if receipt['action'].get('supported') else '仅保存提案，未执行这次修改；实施与回退方案待补齐。',
                              now + 86400, now, now))
                conn.execute('UPDATE companion_goal_decisions SET goal_statement=? WHERE decision_id=?', (goal['statement'], did))
                self._event(conn, did, 'proposed', {'run_id': scope.run_id}, actor='runtime')
            else:
                did = prior['decision_id']
                if prior['status'] == 'stale':
                    conn.execute("UPDATE companion_goal_decisions SET status='draft',proposal_json='{}',version=version+1,expires_at=?,note='旧决定已失效，需重新核对方案',run_id=?,updated_at=? WHERE decision_id=?", (now + 86400, scope.run_id, now, did))
                    self._event(conn, did, 'renewed', {'run_id': scope.run_id}, actor='runtime')
            result = conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=?', (did,)).fetchone()
            if result['status'] in {'pending', 'deferred', 'rejected'}:
                self._wait(conn, scope.goal_id, scope.phase_id, scope.node_id, did, receipt['reason'])
        return self._decode(result)

    def draft(self, goal_id: str, phase_id: str, *, node_id: str | None = None,
              run_id: str = '', reason: str = '') -> dict:
        """B 主动发起一条待补全的变更提案（不需要先被 Host 拦截）。

        存在的理由很具体：``propose()`` 只被工具行动门在拦截时调用，于是
        「主动想改」没有任何入口——B 取证做完，`goal_change_proposal list`
        返回空数组，只能靠猜 ``decision_id`` 去 read/submit，全部
        ``goal_decision_not_found``，最后 goal_finish(wait) 放弃。等于把自我
        改进的唯一通道关掉。

        关键边界：这里**只解决「无法发起」**，不放开执行。``action.supported``
        固定为 False，因此 decide 的 approve 分支会以
        ``goal_action_execution_not_supported`` 拒绝——提案只能走
        accept_plan/adjust 这类「方案层」决定，真正执行仍需原来的工具级拦截
        与一次性批准。这条不是提示词约束，是代码路径上根本不存在执行分支。
        """
        now = time.time()
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            goal = conn.execute(
                "SELECT * FROM companion_goals WHERE goal_id=? AND phase_id=? AND status='active'",
                (goal_id, phase_id)).fetchone()
            if goal is None:
                raise ValueError('goal_phase_inactive')
            if node_id:
                node = conn.execute(
                    "SELECT * FROM companion_goal_nodes WHERE node_id=? AND phase_id=?",
                    (node_id, phase_id)).fetchone()
                if node is None:
                    raise ValueError('goal_node_not_found')
            # 同一目标+阶段已有未决提案时直接复用，避免每次醒来都造一条新记录
            # 把决定队列灌满（B 反复醒来是常态，不是每轮都该产生新提案）。
            prior = conn.execute(
                "SELECT * FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? "
                "AND status IN ('draft','pending') ORDER BY created_at DESC LIMIT 1",
                (goal_id, phase_id)).fetchone()
            if prior is not None:
                return self._decode(prior)
            did = str(uuid.uuid4())
            conn.execute(
                'INSERT INTO companion_goal_decisions(decision_id,fingerprint,goal_id,phase_id,node_id,'
                'task_id,run_id,policy_version,status,reason,action_json,evidence_json,benefit,'
                'verification,rollback,expires_at,created_at,updated_at) '
                "VALUES (?,?,?,?,?,?,?,?,'draft',?,?,?,?,?,?,?,?,?)",
                (did, 'agent-draft:' + did, goal_id, phase_id, node_id, None, run_id, 1,
                 reason or 'B 主动发起的变更提案，待补全依据与方案',
                 json.dumps({'supported': False, 'tool': None,
                             'origin': 'agent_draft'}, ensure_ascii=False),
                 '[]', '', '', '仅保存提案，未执行任何修改；实施与回退方案待补齐。',
                 now + 86400, now, now))
            conn.execute("UPDATE companion_goal_decisions SET goal_statement=? WHERE decision_id=?",
                         (goal['statement'], did))
            self._event(conn, did, 'drafted', {'run_id': run_id}, actor='agent_b')
            return self._decode(conn.execute(
                'SELECT * FROM companion_goal_decisions WHERE decision_id=?', (did,)).fetchone())

    @staticmethod
    def _wait(conn, goal_id, phase_id, node_id, did, reason):
        conn.execute("UPDATE companion_goals SET stage='awaiting_decision',reason=?,next_wake_at=NULL WHERE goal_id=? AND phase_id=?",
                     ('等待你决定：' + reason, goal_id, phase_id))
        if node_id:
            conn.execute("UPDATE companion_goal_nodes SET status='awaiting_decision',reason=?,updated_at=? WHERE node_id=?",
                         ('等待你决定；决定记录 ' + did, time.time(), node_id))

    def submit(self, goal_id, phase_id, decision_id, version, proposal):
        """B fills a captured operation's brief; cannot supply supported/path/base."""
        brief = ChangeProposal.model_validate(proposal).model_dump()
        self.refresh()
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=? AND goal_id=? AND phase_id=?',
                               (decision_id, goal_id, phase_id)).fetchone()
            data = self._decode(row)
            if row['version'] != version:
                if data['proposal'] == brief and row['version'] == version + 1 and row['status'] == 'pending':
                    return data
                raise ValueError('decision_version_conflict: 先 list/read 当前版本后再提交')
            if row['status'] not in {'draft', 'superseded'}:
                raise ValueError('decision_state_conflict')
            goal = conn.execute("SELECT * FROM companion_goals WHERE goal_id=? AND phase_id=? AND status='active'", (goal_id, phase_id)).fetchone()
            if not goal:
                raise ValueError('goal_phase_inactive')
            if brief['benefit'] == goal['statement'] or brief['verification'] == goal['success_signal']:
                raise ValueError('concrete_proposal_required: 收益和验证须针对本次变更，不能照抄总目标/完成标准')
            if data['action'].get('preparation', {}).get('kind') == 'source_variant':
                tests = brief['targeted_tests']
                if not tests:
                    raise ValueError('source_targeted_tests_required: 自身源码方案须先指明现有专项测试，再请求用户决定')
                root = Path(data['action']['root'])
                for name in tests:
                    path = Path(name)
                    if path.is_absolute() or '..' in path.parts or not (root / path).is_file() \
                            or (root / path).resolve() != root / path:
                        raise ValueError('source_targeted_test_unavailable: 先核对现有测试的相对路径，再提交方案：' + name)
            conn.execute("UPDATE companion_goal_decisions SET proposal_json=?,evidence_json=?,benefit=?,verification=?,rollback=?,status='pending',version=version+1,expires_at=?,updated_at=? WHERE decision_id=?",
                (json.dumps(brief, ensure_ascii=False), json.dumps(brief['evidence'], ensure_ascii=False), brief['benefit'], brief['verification'], brief['rollback'], time.time()+86400, time.time(), decision_id))
            self._event(conn, decision_id, 'proposal_submitted', {'version': version+1}, actor='agent_b')
            self._wait(conn, goal_id, phase_id, row['node_id'], decision_id, brief['title'])
            return self._decode(conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=?', (decision_id,)).fetchone())

    def refresh(self):
        now = time.time()
        with self.goals.connect() as conn:
            for row in conn.execute("SELECT d.*,g.phase_id AS current_phase,g.status AS goal_status,g.source AS goal_source,"
                                    "p.policy_json,COALESCE(p.version,1) AS current_policy "
                                    "FROM companion_goal_decisions d JOIN companion_goals g ON g.goal_id=d.goal_id "
                                    "LEFT JOIN companion_goal_policies p ON p.goal_id=d.goal_id WHERE d.status IN ('draft','pending','approved','plan_accepted','deferred')").fetchall():
                reason = ''
                if row['phase_id'] != row['current_phase'] or row['goal_status'] in {'ended', 'completed'}:
                    reason = '目标执行阶段已改变'
                elif row['policy_version'] != row['current_policy']:
                    reason = '目标行动规则已改变'
                elif row['status'] != 'deferred' and row['expires_at'] <= now:
                    reason = '决定有效期已过'
                action = json.loads(row['action_json'])
                policy = json.loads(row['policy_json']) if row['policy_json'] else DEFAULT_POLICY
                if not reason and row['goal_source'] == 'user' and policy.get('file_write') == 'allow' \
                        and row['status'] in {'draft', 'pending', 'plan_accepted'} \
                        and action.get('tool') in {'edit_file', 'write_file'} \
                        and Path(action.get('path', '')).name not in {'AGENTS.md', 'CLAUDE.md'} \
                        and action.get('class') in {'ui_change', 'runtime_change'} \
                        and action.get('supported') is False \
                        and row['reason'] == '自身代码或启用型产物需隔离变体与验证适配；当前仅保存提案':
                    # Retire only the obsolete automatic gate, not a human
                    # rejection/deferral or a requested ask/deny rule. Never
                    # approve or replay stored edits: the next tool call must
                    # recheck its current file, scope and Host protections.
                    note = '用户目标已允许文件修改，旧逐文件隔离提案自动归档；重新核对当前文件后按目标执行'
                    conn.execute("UPDATE companion_goal_decisions SET status='superseded',version=version+1,note=?,updated_at=? WHERE decision_id=?",
                                 (note, now, row['decision_id']))
                    self._event(conn, row['decision_id'], 'user_write_gate_removed', {'reason': note}, actor='runtime')
                    if row['node_id']:
                        conn.execute("UPDATE companion_goal_nodes SET status='evaluating',reason=?,next_wake_at=NULL "
                                     "WHERE node_id=? AND phase_id=? AND status='awaiting_decision' "
                                     "AND NOT EXISTS(SELECT 1 FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? AND node_id=? "
                                     "AND status IN ('pending','approved','executing','deferred','rejected','plan_accepted'))",
                                     (note, row['node_id'], row['phase_id'], row['goal_id'], row['phase_id'], row['node_id']))
                    if not conn.execute("SELECT 1 FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? "
                                        "AND status IN ('pending','approved','executing','deferred','rejected','plan_accepted') LIMIT 1",
                                        (row['goal_id'], row['phase_id'])).fetchone():
                        self._wake(conn, row, note)
                    continue
                if not reason and row['status'] == 'pending' and action.get('class') == 'unsupported' \
                        and row['reason'] == '当前没有该工具的目标级受限执行适配；可记录方案，不能直接执行':
                    # Retire the old technical-adapter prompt, never turn it
                    # into an approval or replay its arguments automatically.
                    note = '日常工具已恢复沿用会话权限，此技术待办自动归档；B 将重新判断下一步'
                    conn.execute("UPDATE companion_goal_decisions SET status='superseded',version=version+1,note=?,updated_at=? WHERE decision_id=?", (note, now, row['decision_id']))
                    self._event(conn, row['decision_id'], 'routine_tool_gate_removed', {'reason': note}, actor='runtime')
                    self._wake(conn, row, note)
                    continue
                if not reason and row['status'] == 'approved' and row['proposal_json'] == '{}':
                    reason = '旧批准缺少具体方案，需重新核对后审阅'
                if not reason and row['status'] == 'pending' and row['proposal_json'] == '{}':
                    conn.execute("UPDATE companion_goal_decisions SET status='draft',version=version+1,note='请B先补齐具体方案',updated_at=? WHERE decision_id=?", (now, row['decision_id']))
                    self._wake(conn, row, 'B需补齐具体方案后再请求决定')
                    continue
                if not reason and action.get('base_hash') is not None:
                    path = Path(action['path'])
                    try:
                        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() and path.stat().st_size <= 2*1024*1024 else 'missing'
                        if path.resolve() != path or actual != action['base_hash']:
                            reason = '基础文件版本或真实路径已改变'
                    except OSError:
                        reason = '基础文件已不可访问'
                if reason:
                    conn.execute("UPDATE companion_goal_decisions SET status='stale',version=version+1,note=?,updated_at=? WHERE decision_id=?", (reason, now, row['decision_id']))
                    self._event(conn, row['decision_id'], 'stale', {'reason': reason}, actor='runtime')
                    # Same phase can investigate the change; old approvals cannot run.
                    self._wake(conn, row, reason)

    @staticmethod
    def _wake(conn, row, reason):
        conn.execute("UPDATE companion_goals SET stage='execute',reason=?,next_wake_at=NULL WHERE goal_id=? AND phase_id=? AND status IN ('active','paused') AND stage='awaiting_decision'",
                     (reason, row['goal_id'], row['phase_id']))
        if row['node_id']:
            conn.execute("UPDATE companion_goal_nodes SET status='evaluating',reason=?,next_wake_at=NULL WHERE node_id=? AND phase_id=? AND status='awaiting_decision'",
                         (reason, row['node_id'], row['phase_id']))

    def decide(self, decision_id: str, version: int, action: str, note: str = ''):
        if action not in {'approve', 'accept_plan', 'reject', 'defer', 'adjust', 'reconsider', 'revoke'} or len(note) > 4000:
            raise ValueError('invalid_goal_decision')
        if action == 'adjust' and not note.strip():
            raise ValueError('decision_adjustment_required')
        self.refresh()
        with self.goals.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=?', (decision_id,)).fetchone()
            data = self._decode(row)
            last = conn.execute("SELECT action,detail_json FROM companion_goal_decision_events WHERE decision_id=? AND actor='human_host' ORDER BY seq DESC LIMIT 1", (decision_id,)).fetchone()
            if row['version'] != version:
                if last and last[0] == action and row['version'] == version + 1 and json.loads(last['detail_json']).get('note', '') == note.strip():
                    return data  # Same UI request replay, never replay the action.
                raise ValueError('decision_version_conflict')
            allowed = {'approve': {'pending'}, 'reject': {'pending', 'deferred'}, 'defer': {'pending'},
                       'adjust': {'draft', 'pending', 'deferred', 'plan_accepted'}, 'accept_plan': {'pending'}, 'reconsider': {'deferred', 'rejected', 'failed'}, 'revoke': {'approved', 'plan_accepted', 'executing'}}
            if row['status'] not in allowed[action]:
                raise ValueError('decision_state_conflict')
            goal = self.goals.goal(row['goal_id'])
            if goal['phase_id'] != row['phase_id'] or goal['status'] in {'ended', 'completed'}:
                raise ValueError('goal_phase_inactive')
            if action == 'revoke' and conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_broker_actions'").fetchone():
                written = conn.execute("SELECT 1 FROM companion_goal_broker_actions WHERE decision_id=? AND status IN ('written','completed')", (decision_id,)).fetchone()
                if written:
                    raise ValueError('decision_action_already_executed')
            if action == 'approve' and not data['action'].get('supported'):
                raise ValueError('goal_action_execution_not_supported')
            if action in {'approve', 'accept_plan'} and not data['proposal_complete']:
                raise ValueError('concrete_proposal_required')
            if action == 'accept_plan' and data['action'].get('supported'):
                raise ValueError('decision_is_execution_request')
            status = {'approve': 'approved', 'reject': 'rejected', 'defer': 'deferred', 'adjust': 'superseded',
                      'accept_plan': 'plan_accepted', 'reconsider': 'pending' if data['proposal_complete'] else 'draft', 'revoke': 'rejected'}[action]
            conn.execute('UPDATE companion_goal_decisions SET status=?,version=version+1,note=?,expires_at=?,updated_at=? WHERE decision_id=?',
                         (status, note.strip(), time.time() + (3600 if action == 'approve' else 86400), time.time(), decision_id))
            self._event(conn, decision_id, action, {'note': note.strip(), 'version': version + 1})
            if action in {'approve', 'accept_plan', 'adjust'}:
                self._wake(conn, row, '用户同意这次限定操作' if action == 'approve' else '用户同意方案，可准备隔离候选；尚未批准应用、启用或重启' if action == 'accept_plan' else '用户调整要求：' + note.strip())
            elif action == 'revoke':
                conn.execute("UPDATE companion_goals SET stage='awaiting_decision',reason='用户撤销批准' WHERE goal_id=? AND phase_id=?", (row['goal_id'], row['phase_id']))
                if row['node_id']:
                    conn.execute("UPDATE companion_goal_nodes SET status='awaiting_decision',reason='用户撤销批准' WHERE node_id=?", (row['node_id'],))
            result = conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=?', (decision_id,)).fetchone()
        return self._decode(result)

    def for_goal(self, goal_id: str, phase_id: str) -> list[dict]:
        with self.goals.connect() as conn:
            rows = conn.execute('SELECT * FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? ORDER BY created_at DESC LIMIT 24', (goal_id, phase_id)).fetchall()
        return [self._decode(row) for row in rows]

    def read(self, goal_id: str, phase_id: str, decision_id: str) -> dict:
        with self.goals.connect() as conn:
            row = conn.execute('SELECT * FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? AND decision_id=?',
                               (goal_id, phase_id, decision_id)).fetchone()
        return self._decode(row)

    def waiting_for_goal(self, goal_id: str, phase_id: str) -> list[dict]:
        # A newer unfinished draft must not hide an older real user decision.
        with self.goals.connect() as conn:
            rows = conn.execute("SELECT * FROM companion_goal_decisions WHERE goal_id=? AND phase_id=? "
                "AND status IN ('pending','approved','executing','deferred','rejected') "
                "ORDER BY status='pending' DESC,updated_at DESC LIMIT 24", (goal_id, phase_id)).fetchall()
        return [self._decode(row) for row in rows]

    def recover(self):
        """A lost receipt never authorizes replay of an uncertain write."""
        with self.goals.connect() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_broker_actions'").fetchone():
                return
            for action in conn.execute("SELECT * FROM companion_goal_broker_actions WHERE status IN ('executing','written')").fetchall():
                completed = action['status'] == 'written'
                status = 'completed' if completed else 'failed'
                if action['decision_id']:
                    conn.execute("UPDATE companion_goal_decisions SET status=?,note='执行回执中断，恢复前先核对实际文件与工具记录',updated_at=? WHERE decision_id=? AND status='executing'",
                                 (status, time.time(), action['decision_id']))
                    row = conn.execute('SELECT * FROM companion_goal_decisions WHERE decision_id=?', (action['decision_id'],)).fetchone()
                    if row:
                        self._event(conn, row['decision_id'], 'reconciled', {'status': status}, actor='runtime')
                        self._wake(conn, row, '执行曾中断，先核对已有结果，不能直接重放')
                conn.execute('UPDATE companion_goal_broker_actions SET status=? WHERE action_id=?', (status, action['action_id']))
            conn.execute('DELETE FROM companion_goal_write_leases')

    def snapshot(self) -> list[dict]:
        self.refresh()
        with self.goals.connect() as conn:
            rows = conn.execute("SELECT * FROM companion_goal_decisions ORDER BY status IN ('pending','approved','deferred') DESC,created_at DESC LIMIT 200").fetchall()
            result = []
            for row in rows:
                data = self._decode(row)
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_broker_actions'").fetchone():
                    receipt = conn.execute('SELECT action_id,status,action_json FROM companion_goal_broker_actions WHERE decision_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1', (row['decision_id'],)).fetchone()
                    if receipt:
                        data['execution_receipt'] = {'action_id': receipt['action_id'], 'status': receipt['status'],
                                                     'rollback_point': json.loads(receipt['action_json']).get('rollback_point')}
                if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_source_variants'").fetchone():
                    variant = conn.execute('SELECT manifest_json,status FROM companion_source_variants WHERE plan_id=? OR decision_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1',
                                           (row['decision_id'], row['decision_id'])).fetchone()
                    if variant:
                        manifest = json.loads(variant['manifest_json'])
                        data['source_variant'] = {k: manifest[k] for k in ('generation_id', 'parent', 'change_set', 'diff',
                            'evaluations', 'error', 'rollback_to', 'activation', 'application_decision_id') if k in manifest}
                        data['source_variant']['status'] = variant['status']
                        for group in (data['source_variant'].get('evaluations') or {}).values():
                            for evaluation in group:
                                if isinstance(evaluation.get('output'), str):
                                    evaluation['output'] = evaluation['output'][:4000]
                data['history'] = [dict(r) for r in conn.execute('SELECT action,actor,detail_json,created_at FROM companion_goal_decision_events WHERE decision_id=? ORDER BY seq', (row['decision_id'],))]
                result.append(data)
        return result
