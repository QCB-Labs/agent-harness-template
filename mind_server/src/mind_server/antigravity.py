"""Antigravity's step-indexed transcript reader (no call ids in transcripts)."""
import json
from pathlib import Path
import re


def tool_name(call):
    if call['name'] == 'call_mcp_tool':
        return call['args']['ServerName'] + '.' + call['args']['ToolName']
    return call['name']


def strip_times(text):
    return re.sub(r'\A(?:(?:Created At:|Completed At:)[^\r\n]*(?:\r?\n|$))+', '', text)


def read(conversation, cursor, data, file, store, fallback=False):
    """Read only complete lines; preserve byte offsets for the existing sweeper."""
    previous = {}
    steps, gaps = [], []
    offset = 0
    from .capture import rebuild
    records = rebuild(store)
    hooks = {row.get('step'): row['event'] for row in records.values()
             if row['event']['conversation'] == conversation}
    for line in data.splitlines(keepends=True):
        if not line.endswith(b'\n'):
            break
        end = offset + len(line)
        try:
            row = json.loads(line)
            number = row['step_index']
            if end > cursor['offset'] and row['type'] == 'GENERIC':
                planner = previous.get(number - 1, {})
                calls = planner.get('tool_calls', [])
                if planner.get('type') == 'PLANNER_RESPONSE' and len(calls) == 1:
                    tool = tool_name(calls[0])
                    output = Path(file).parent.parent / 'steps' / str(number) / 'output.txt'
                    raw = output.read_bytes().decode('utf-8') if output.exists() else row.get('content', '')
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
