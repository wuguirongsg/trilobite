"""Read-only UI projection of isolated deliberation. Never model context."""
from __future__ import annotations

import json

from tlb_agent.core.observability import redact_value


def revisions(goals, run_ids):
    if not run_ids:
        return {}
    with goals.connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_context_review_events'").fetchone():
            return {}
        marks = ','.join('?' for _ in run_ids)
        rows = conn.execute('SELECT r.run_id,MAX(e.rowid) AS seq,MAX(r.finished_at) AS finished '
            'FROM companion_context_reviews r LEFT JOIN companion_context_review_events e ON e.review_id=r.review_id '
            f'WHERE r.run_id IN ({marks}) GROUP BY r.run_id', tuple(run_ids)).fetchall()
    return {r['run_id']:f"{r['seq'] or 0}:{r['finished'] or 0}" for r in rows}


def trace(goals, run_id, *, limit=160):
    """Exclude prompts, source snapshots and thought bodies at the SQL boundary."""
    with goals.connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='companion_context_reviews'").fetchone():
            return []
        reviews = conn.execute('SELECT review_id,purpose,status,created_at,finished_at,result_json FROM '
            'companion_context_reviews WHERE run_id=? ORDER BY created_at', (run_id,)).fetchall()
        result=[]
        for review in reviews:
            rows = conn.execute("SELECT seq,kind,created_at,CASE WHEN kind='read_result' THEN json_object("
                "'reference',json_extract(body_json,'$.reference'),'offset',json_extract(body_json,'$.offset'),"
                "'chars',length(json_extract(body_json,'$.content')),'next_offset',json_extract(body_json,'$.next_offset'),"
                "'preview',substr(json_extract(body_json,'$.content'),1,1200),'error',json_extract(body_json,'$.error')) "
                'ELSE body_json END AS body FROM companion_context_review_events WHERE review_id=? '
                "AND kind IN ('model_progress','read_request','read_result','model_result','inspection_deferred','inspection_reused') "
                'ORDER BY seq DESC LIMIT ?', (review['review_id'],limit)).fetchall()
            entries=[]
            for row in reversed(rows):
                body=json.loads(row['body'])
                if row['kind']=='model_progress':
                    if body.get('event') not in {'llm.attempt.start','llm.first_activity','llm.stream.progress',
                        'llm.attempt.done','llm.attempt.error','llm.attempt.cancelled','fallback.triggered'}:
                        continue
                    fields=('event','mode','attempt','duration_ms','timeout_seconds','error_summary','error_type',
                        'stream_chunks','text_chars','reasoning_chars','tool_argument_chars','last_activity_ms',
                        'last_content_ms','idle_ms','outcome','transport_fallbacks')
                elif row['kind'] in {'read_request','read_result'}:
                    fields=('reference','offset','chars','next_offset','preview','error')
                elif row['kind']=='inspection_reused':
                    fields=('sources',)
                else:
                    fields=('action','reason','task','wake_condition','next_check_seconds')
                entry={k:body[k] for k in fields if k in body}
                for k in ('preview','reason','task','error_summary','error','wake_condition'):
                    if isinstance(entry.get(k),str):entry[k]=entry[k][:1600]
                entries.append(redact_value({'seq':row['seq'],'kind':row['kind'],'created_at':row['created_at'],**entry}))
            final=json.loads(review['result_json'] or '{}')
            result.append({k:review[k] for k in ('review_id','purpose','status','created_at','finished_at')} | {
                'error':redact_value(str(final.get('error') or ''))[:1000], 'entries':entries,
                'earlier_entries_omitted':bool(len(rows)==limit and conn.execute(
                    "SELECT 1 FROM companion_context_review_events WHERE review_id=? AND seq<? "
                    "AND kind IN ('model_progress','read_request','read_result','model_result','inspection_deferred','inspection_reused') LIMIT 1",
                    (review['review_id'],rows[-1]['seq'])).fetchone())})
    return result
