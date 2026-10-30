"""Durable, idempotent Host acknowledgements; never replay the tool itself."""
from __future__ import annotations

import asyncio
import logging

from tlb_agent.core.async_io import run_sync_write
from tlb_agent.core.companion_goals import CompanionGoalStore

logger = logging.getLogger(__name__)


def _store(db_path):
    store = CompanionGoalStore(db_path)
    with store.connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS companion_action_receipts ('
                     'action_id TEXT PRIMARY KEY, ok INTEGER NOT NULL)')
    return store


async def acknowledge(db_path, action_id, ok):
    store = _store(db_path)
    with store.connect() as conn:
        conn.execute('INSERT INTO companion_action_receipts VALUES (?,?) ON CONFLICT(action_id) '
                     'DO UPDATE SET ok=MAX(ok,excluded.ok)', (action_id, int(ok)))
        effective = conn.execute('SELECT ok FROM companion_action_receipts WHERE action_id=?', (action_id,)).fetchone()[0]
    return await _send(store, action_id, effective)


async def _send(store, action_id, ok, attempts=3):
    from tlb_agent.core import host_client
    for attempt in range(attempts):
        try:
            await run_sync_write(host_client.finish_companion_goal_action, action_id, bool(ok))
        except Exception:
            if attempt < attempts - 1:
                await asyncio.sleep(0.05 * (attempt + 1))
                continue
            logger.warning('Goal action %s acknowledgement pending; tool will not be replayed', action_id)
            return False
        with store.connect() as conn:
            conn.execute('DELETE FROM companion_action_receipts WHERE action_id=? AND ok=?', (action_id, int(ok)))
        return True


async def reconcile_receipts(db_path):
    """Retry pending finishes, including pre-outbox writes already committed by Host."""
    store = _store(db_path)
    with store.connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_goal_broker_actions'").fetchone():
            # written is a Host-committed file effect, not an inference about a
            # running or timed-out external command. Never expire executing leases.
            conn.execute('INSERT INTO companion_action_receipts SELECT a.action_id,1 '
                         'FROM companion_goal_broker_actions a JOIN companion_goal_write_leases l '
                         "ON l.action_id=a.action_id WHERE a.status='written' "
                         'ON CONFLICT(action_id) DO UPDATE SET ok=1')
        rows = conn.execute('SELECT action_id,ok FROM companion_action_receipts LIMIT 4').fetchall()
    for row in rows:
        await _send(store, row['action_id'], row['ok'], attempts=1)
