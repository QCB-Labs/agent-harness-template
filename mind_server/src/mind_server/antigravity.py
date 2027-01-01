"""Antigravity's step-indexed transcript reader (no call ids in transcripts)."""
import json
from pathlib import Path
import re


def tool_name(call):
    if call['name'] == 'call_mcp_tool':
        return call['args']['ServerName'] + '.' + call['args']['ToolName']
    if call['name'] == 'read_resource' and call['args'].get('ServerName') == 'mind':
        return 'mind.resource'  # the mind's own reads are never captured, like its tools
    return call['name']


def strip_times(text):
    return re.sub(r'\A(?:(?:Created At:|Completed At:)[^\r\n]*(?:\r?\n|$))+', '', text)


def read(conversation, cursor, data, file, store, fallback=False):
    """Read only complete lines; preserve byte offsets for the existing sweeper."""
    previous = {}
    steps, gaps = [], []
    offset = 0
    from .capture import observation_records
    records = observation_records(store)
    hooks = {row.get('step'): row['event'] for row in records.values()
             if row['event']['conversation'] == conversation}
    pending = []  # the latest planner step's calls whose results haven't been met yet
    for line in data.splitlines(keepends=True):
        if not line.endswith(b'\n'):
            break
        end = offset + len(line)
        try:
            row = json.loads(line)
            number = row['step_index']
            if row['type'] == 'PLANNER_RESPONSE':
                # A planner step with k calls owns the next k GENERIC steps, in call order
                # (rehearsal 1: two calls at step 7, results at steps 8 and 9).
                pending = list(row.get('tool_calls') or [])
            call = pending.pop(0) if row['type'] == 'GENERIC' and pending else None
            if end > cursor['offset'] and call is not None:
                tool = tool_name(call)
                output = Path(file).parent.parent / 'steps' / str(number) / 'output.txt'
                root = Path(store.config.capture.transcripts).resolve()
                output = output.resolve()
                if output.exists() and not output.is_relative_to(root):
                    gaps.append(dict(conversation=conversation, reason='transcript_outside_scope', offset=offset))
                    break
                raw = output.read_bytes().decode('utf-8') if output.is_file() else row.get('content', '')
                # Mind calls and configured ignored tools land nothing, so never wait on their hook.
                if (number not in hooks and not fallback and not tool.startswith('mind.')
                        and tool not in store.config.capture.ignore_tools):
                    break
                event = hooks.get(number, dict(client='antigravity', conversation=conversation,
                                               call='step-' + str(number), part=0))
                item = dict(step=number, call=event['call'], tool=tool, result=strip_times(raw),
                            client='antigravity', part=event['part'])
                if row.get('status') in ('ERROR', 'FAILED', 'CANCELLED'):
                    item['error'] = item.pop('result')
                steps.append((item, end))
            previous[number] = row
        except (ValueError, KeyError, TypeError):
            gaps.append(dict(conversation=conversation, reason='invalid_step', offset=offset))
            break
        offset = end
    return steps, gaps
