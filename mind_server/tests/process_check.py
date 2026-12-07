"""Conservative AST check for process launches, including imported aliases."""
import ast

LAUNCHES = {'subprocess.' + name for name in ('run', 'Popen', 'call', 'check_call', 'check_output')}
LAUNCHES |= {'asyncio.create_subprocess_exec', 'asyncio.create_subprocess_shell'}


def unsafe_calls(source):
    tree = ast.parse(source)
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases[item.asname or item.name] = item.name
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                aliases[item.asname or item.name] = f'{node.module}.{item.name}'

    def name(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return name(node.value) + '.' + node.attr
        return ''

    # Also recognize simple local aliases of imported launch functions.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    aliases[target.id] = name(node.value)
    failures = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = name(node.func)
        if function in {'os.system', 'os.popen'} or function.startswith('os.spawn'):
            failures.append((node.lineno, function))
        elif function in LAUNCHES:
            keywords = {kw.arg: kw.value for kw in node.keywords}
            if 'input' not in keywords and name(keywords.get('stdin')) != 'subprocess.DEVNULL':
                failures.append((node.lineno, function))
    return sorted(failures)
