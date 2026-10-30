"""Versioned goal-specific working methods, not executable permissions."""
from __future__ import annotations

import json
import time
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from tlb_agent.core.companion_work_ledger import check_phase, encoded, WORK_REQUEST_KEY_MAX_CHARS
from tlb_agent.core.companion_management import MANAGER_GUIDE

PROCEDURE_REASON_MAX_CHARS = 2000


class GoalProcedure(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    approach: str = Field(min_length=1, max_length=6000, description='Concrete workflow, steps and B/A responsibilities; Markdown allowed')
    information_sources: list[str] = Field(min_length=1, max_length=12)
    actions: list[str] = Field(min_length=1, max_length=12, description='B decides and assigns routine authorized actions; only genuine major direction or authority changes need user decisions')
    deliverables: list[str] = Field(min_length=1, max_length=12)
    verification: str = Field(min_length=1, max_length=3000)
    mode: Literal['once', 'periodic', 'continuous']
    interval_seconds: int = Field(default=3600, ge=60, le=2592000)
    template_id: str | None = Field(default=None, max_length=128)


DEFAULT_PROCEDURE = GoalProcedure(
    title='基于真实使用证据持续改进 Trilobite',
    approach='1. 增量观察主 Agent 的真实对话和执行，结合工作账本定位线索。\n'
             '2. 核对当前实现和既有技能，区分系统、环境、模型和意图变化，归并已有问题。\n'
             '3. 拆出有证据和验收方法的子任务，优先委派 A。\n'
             '4. 核验实际结果与成本，记录下一步；没有新证据时等待。',
    information_sources=['已授权主智能体运行与用户可见历史', '相关项目、任务和运行日志'],
    actions=['自主调查、分析并整理提案，按已有授权执行常规工作',
             '实质界面或自身运行代码变更先征求用户意见；代码进化保留隔离变体、代际、评测和回退'],
    deliverables=['有来源的问题与改进记录', '经核验的成果或明确待决定的方案'],
    verification='对照真实执行证据复现并核验，不把提案或 A 自述当作验收，不因项目零任务制造需求。',
    mode='continuous', interval_seconds=900, template_id='builtin:self-improvement')

PROCEDURE_GUIDE = (
    '为给定目标形成可直接向用户说明的工作流程。先考虑现有模板/已加载技能，能复用则调整；'
    '根据目标细化观察、分析、执行/委派A、核验、记录与等待，不把所有目标套成改代码或查系统问题。'
    '写明信息来源、可自主行动及需用户决定的事项、产物、验收、失败处理和B/A分工。'
    '默认B调查拆解并及时派发，A独立执行，B根据真实证据验收；把编码、批量执行等具体步骤明确交A。'
    'B可保留有理由的小型直接处理，不把所有实现写成B的长回合，也不剥离B工具能力。'
    '一次性交付用once，周期交付用periodic，持续观察/监控用continuous，设置合理interval_seconds。'
    '系统默认自我改进目标始终保持continuous。'
    '来源和工具不可用时明确调查/等待，不编造已接入能力。流程不改变主目标，不产生额外授权。'
    '保持方法简明；用户后续可调整。常规已授权工作无需逐项审批。不要输出隐藏思维链。'
)
PROCEDURE_GUIDE += MANAGER_GUIDE
PREPARATION_GUIDE = (
    '本轮是目标流程准备轮：只进行形成工作方法所需的有限调查和技能检索，不落实业务修改/对外动作或派发任务。'
    '结合用户目标、已有技能/模板和可用工具说明具体方法，接下来由系统持久发布流程给用户。'
)

VERIFICATION_GUIDE = (
    '验证先复用已有工具回执和已验收节点，按需回读原始证据；不要把每轮恢复都当成从零开始。'
    '先确认相关文件/测试与环境是否变化，只有改动、失败、新验收标准或证据缺失才重跑对应验证。'
    '不因无关提交改变就重复全量测试；查看用例名用collect-only，不为列名执行全套。'
    '确有偶发失败可有界复测并记录触发条件与结果；修复后做一次相应回归和必要的最终验收。'
    '已通过的测试不代表新改动已验证，历史回执不是新授权。'
)


def migrate(conn):
    conn.executescript('''CREATE TABLE IF NOT EXISTS companion_goal_procedures (
        procedure_id TEXT PRIMARY KEY, goal_id TEXT NOT NULL, phase_id TEXT NOT NULL,
        revision INTEGER NOT NULL, body_json TEXT NOT NULL, reason TEXT NOT NULL,
        run_id TEXT, request_key TEXT NOT NULL, announced_at REAL, created_at REAL NOT NULL,
        UNIQUE(goal_id,phase_id,revision), UNIQUE(goal_id,phase_id,request_key)
    );
    CREATE TABLE IF NOT EXISTS companion_procedure_templates (
        template_id TEXT PRIMARY KEY, procedure_id TEXT NOT NULL UNIQUE,
        goal_id TEXT NOT NULL, phase_id TEXT NOT NULL, title TEXT NOT NULL,
        description TEXT NOT NULL, body_json TEXT NOT NULL, evidence_json TEXT NOT NULL,
        created_at REAL NOT NULL
    );''')
    conn.execute('CREATE TABLE IF NOT EXISTS companion_procedure_save_results ('
                 'goal_id TEXT,phase_id TEXT,request_key TEXT,request_json TEXT NOT NULL,procedure_id TEXT NOT NULL,'
                 'PRIMARY KEY(goal_id,phase_id,request_key))')
    if 'plan_reviewed_at' not in {r[1] for r in conn.execute('PRAGMA table_info(companion_goal_procedures)')}:
        conn.execute('ALTER TABLE companion_goal_procedures ADD COLUMN plan_reviewed_at REAL')
    for table, column, definition in [('companion_goal_task_links', 'procedure_id', 'TEXT'),
                                      ('companion_goal_evaluations', 'procedure_id', 'TEXT'),
                                      ('companion_goals', 'work_round', 'INTEGER NOT NULL DEFAULT 0'),
                                      ('companion_goal_nodes', 'work_round', 'INTEGER NOT NULL DEFAULT 0')]:
        if column not in {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID
    goal = conn.execute('SELECT phase_id FROM companion_goals WHERE goal_id=?', (DEFAULT_GOAL_ID,)).fetchone()
    if goal:
        conn.execute('INSERT OR IGNORE INTO companion_goal_procedures '
            '(procedure_id,goal_id,phase_id,revision,body_json,reason,run_id,request_key,announced_at,created_at) VALUES (?,?,?,?,?,?,?,?,NULL,?)',
            (str(uuid.uuid4()), DEFAULT_GOAL_ID, goal[0], 1, encoded(DEFAULT_PROCEDURE.model_dump()),
             '内置默认流程，用户可以在目标会话中调整工作方法', None, 'builtin', time.time()))


class ProcedureStore:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def decode(row):
        return {**dict(row), 'procedure': json.loads(row['body_json'])} if row else None

    def current(self, goal_id, phase_id):
        with self.store.connect() as conn:
            check_phase(conn, goal_id, phase_id)
            row = conn.execute('SELECT * FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                               'ORDER BY revision DESC LIMIT 1', (goal_id, phase_id)).fetchone()
        value = self.decode(row)
        if value: value.pop('body_json')
        return value

    def publish(self, goal_id, phase_id, procedure, *, expected_revision, reason, request_key, run_id=None):
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('procedure_reason_required: save 必须填写非空 reason（保存或修订原因）；补齐后重试，不要因本错误修改 expected_revision。')
        if len(reason) > PROCEDURE_REASON_MAX_CHARS:
            raise ValueError(f'procedure_reason_too_long: reason 当前 {len(reason)} 字符，最多 {PROCEDURE_REASON_MAX_CHARS}；请简述保存或修订原因。')
        if not isinstance(request_key, str) or not request_key.strip() or len(request_key) > WORK_REQUEST_KEY_MAX_CHARS:
            raise ValueError('procedure_request_key_invalid: save 需要非空 request_key，最多160字符；同一次重试保持相同 key。')
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError('invalid_procedure_revision: expected_revision 必须是非负整数；先 read，尚无流程时用0，否则用读取的 revision。')
        method = GoalProcedure.model_validate(procedure)
        from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID
        if goal_id == DEFAULT_GOAL_ID and method.mode != 'continuous':
            raise ValueError('default_goal_procedure_must_be_continuous')
        body = encoded(method.model_dump())
        request = encoded({'body': body, 'reason': reason, 'expected_revision': expected_revision})
        if len(render({'procedure': json.loads(body), 'revision': expected_revision+1, 'reason': reason})) > 15000:
            raise ValueError('procedure_too_large')
        with self.store.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            check_phase(conn, goal_id, phase_id, write=True)
            result = conn.execute('SELECT * FROM companion_procedure_save_results WHERE goal_id=? AND phase_id=? AND request_key=?',
                                  (goal_id, phase_id, request_key)).fetchone()
            if result:
                if result['request_json'] != request:
                    raise ValueError('procedure_idempotency_conflict')
                value = self.decode(conn.execute('SELECT * FROM companion_goal_procedures WHERE procedure_id=?', (result['procedure_id'],)).fetchone())
                value.pop('body_json')
                return value
            old = conn.execute('SELECT * FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? AND request_key=?',
                               (goal_id, phase_id, request_key)).fetchone()
            if old:
                if old['body_json'] != body or old['reason'] != reason or old['revision'] != expected_revision + 1:
                    raise ValueError('procedure_idempotency_conflict')
                value = self.decode(old)
                value.pop('body_json')
                return value
            revision = conn.execute('SELECT COALESCE(MAX(revision),0) FROM companion_goal_procedures '
                                    'WHERE goal_id=? AND phase_id=?', (goal_id, phase_id)).fetchone()[0]
            if revision != expected_revision:
                raise ValueError(f'procedure_revision_conflict: expected_revision={expected_revision}, current_revision={revision}；'
                                 '请先用 goal_procedure read 读取最新流程，核对后再保存，不要猜版本号或覆盖新内容。')
            previous = conn.execute('SELECT * FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? ORDER BY revision DESC LIMIT 1',
                                    (goal_id, phase_id)).fetchone()
            if previous and previous['body_json'] == body:
                conn.execute('INSERT INTO companion_procedure_save_results VALUES (?,?,?,?,?)',
                             (goal_id, phase_id, request_key, request, previous['procedure_id']))
                value = self.decode(previous)
                value.pop('body_json')
                return value
            pid = str(uuid.uuid4())
            conn.execute('INSERT INTO companion_goal_procedures '
                '(procedure_id,goal_id,phase_id,revision,body_json,reason,run_id,request_key,announced_at,created_at) VALUES (?,?,?,?,?,?,?,?,NULL,?)',
                (pid, goal_id, phase_id, revision+1, body, reason, run_id, request_key, time.time()))
            value = self.decode(conn.execute('SELECT * FROM companion_goal_procedures WHERE procedure_id=?', (pid,)).fetchone())
            value.pop('body_json')
            self.store.event(conn, goal_id, 'procedure_published', {'procedure_id': pid, 'revision': revision+1, 'reason': reason})
            # Preserve verified results. B reviews the changed method and DAG
            # before execution, reopening only explicitly affected criteria.
            # A user refinement can wake an idle target, while paused targets stay paused.
            conn.execute("UPDATE companion_goals SET next_wake_at=NULL,stage='reconcile',reason=? WHERE goal_id=? "
                         "AND phase_id=? AND stage IN ('observe','wait','scheduled_wait')", ('流程已修订，下一轮先核对计划', goal_id, phase_id))
        from tlb_agent.core.companion_work_ledger import WorkLedger
        WorkLedger(self.store).append(goal_id, phase_id, summary=f'工作流程更新为 v{revision+1}',
            data={'procedure_id': pid, 'revision': revision+1, 'reason': reason},
            request_key=f'procedure:{pid}', run_id=run_id, system=True)
        return value

    def needs_plan_review(self, goal):
        method = self.current(goal['goal_id'], goal['phase_id'])
        return bool(method and method['revision'] > 1 and method['plan_reviewed_at'] is None
                    and self.store.nodes(goal['goal_id']))

    def templates(self):
        with self.store.connect() as conn:
            rows = conn.execute('SELECT template_id,title,description,created_at FROM companion_procedure_templates '
                                'ORDER BY created_at DESC LIMIT 20').fetchall()
        return [{'template_id': 'builtin:self-improvement', 'title': DEFAULT_PROCEDURE.title,
                 'description': '基于真实使用证据的系统改进流程'}] + [dict(r) for r in rows]

    def template(self, template_id):
        if template_id == 'builtin:self-improvement':
            return {'template_id': template_id, 'procedure': DEFAULT_PROCEDURE.model_dump()}
        with self.store.connect() as conn:
            row = conn.execute('SELECT * FROM companion_procedure_templates WHERE template_id=?', (template_id,)).fetchone()
        if row is None:
            raise ValueError('procedure_template_not_found')
        return {'template_id': template_id, 'description': row['description'], 'procedure': json.loads(row['body_json']),
                'evidence_refs': json.loads(row['evidence_json']), 'instructions': '复用前核对适用性；模板不授予新权限。'}

    def share(self, goal_id, phase_id, expected_revision, description):
        if not description.strip() or len(description) > 1000:
            raise ValueError('template_description_required')
        with self.store.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            check_phase(conn, goal_id, phase_id)
            row = conn.execute('SELECT * FROM companion_goal_procedures WHERE goal_id=? AND phase_id=? '
                               'ORDER BY revision DESC LIMIT 1', (goal_id, phase_id)).fetchone()
            if row is None or row['revision'] != expected_revision:
                raise ValueError(f'procedure_revision_conflict: expected_revision={expected_revision}, current_revision={row["revision"] if row else 0}；'
                                 '请先用 goal_procedure read 读取当前流程，再选择要分享的版本。')
            verified = conn.execute("SELECT evidence_json FROM companion_goal_evaluations WHERE goal_id=? AND phase_id=? "
                "AND procedure_id=? AND kind IN ('cycle_completed','verified_complete')",
                (goal_id, phase_id, row['procedure_id'])).fetchall()
            refs = sorted({ref for r in verified for ref in json.loads(r[0]) if ref.startswith(('goal-run:', 'a-run:'))})
            if not refs:
                raise ValueError('procedure_requires_verified_result_before_sharing')
            tid = 'procedure:' + row['procedure_id']
            conn.execute('INSERT OR IGNORE INTO companion_procedure_templates VALUES (?,?,?,?,?,?,?,?,?)',
                (tid, row['procedure_id'], goal_id, phase_id, json.loads(row['body_json'])['title'], description,
                 row['body_json'], json.dumps(refs), time.time()))
        return self.template(tid)

    def announce_pending(self, messages):
        from tlb_agent.core.companion_goal_conversations import conversation_id, bind_speech_phase
        from tlb_agent.core.companion_goal_phases import bind_execution
        with self.store.connect() as conn:
            rows = conn.execute('SELECT p.* FROM companion_goal_procedures p JOIN companion_goals g ON '
                "g.goal_id=p.goal_id AND g.phase_id=p.phase_id WHERE p.announced_at IS NULL AND g.status IN ('active','paused') "
                'ORDER BY p.created_at LIMIT 16').fetchall()
        for row in rows:
            value = self.decode(row)
            with bind_execution(None), bind_speech_phase(row['goal_id'], row['phase_id'], self.store.db_path):
                messages.append_agent(conversation_id=conversation_id(row['goal_id']), task_id=None,
                    channel='user_b', sender='agent_b', kind='goal_procedure', content=render(value),
                    idempotency_key=f"goal-procedure:{row['procedure_id']}")
            with self.store.connect() as conn:
                conn.execute('UPDATE companion_goal_procedures SET announced_at=? WHERE procedure_id=?', (time.time(), row['procedure_id']))


def render(value):
    p = value['procedure']
    mode = {'once': '一次性交付', 'periodic': '周期执行', 'continuous': '持续观察与推进'}[p['mode']]
    lines = lambda items: '\n'.join('- ' + x for x in items)
    return (f"### 目标工作流程 · v{value['revision']}\n\n**{p['title']}**\n\n{p['approach']}\n\n"
        f"**信息来源**\n{lines(p['information_sources'])}\n\n**行动范围**\n{lines(p['actions'])}\n\n"
        f"**交付成果**\n{lines(p['deliverables'])}\n\n**结果核验**\n{p['verification']}\n\n"
        f"**持续方式**：{mode}" + (f"；每轮完成后约 {p['interval_seconds']} 秒再检查" if p['mode'] != 'once' else '') +
        f"\n\n调整依据：{value['reason']}\n\n你可以直接在此对话中提出调整。常规工作按已有授权推进；需要重大决定的事项会单独说明。")


def task_procedure_current(conn, task_id):
    row = conn.execute('SELECT l.procedure_id,(SELECT procedure_id FROM companion_goal_procedures p '
        'WHERE p.goal_id=l.goal_id AND p.phase_id=l.phase_id ORDER BY revision DESC LIMIT 1) AS current_id '
        'FROM companion_goal_task_links l WHERE l.task_id=?', (task_id,)).fetchone()
    return row is None or row[0] is None or row[0] == row[1]
