"""Writes .vscode run configurations for THIS laptop (called by '4 Open CLI source in VS Code.bat')."""
import json, os, sys
repo, py, cache, root, guard = sys.argv[1:6]
pkg = os.path.dirname(os.path.dirname(os.path.abspath(repo)))
vs = os.path.join(repo, '.vscode')
os.makedirs(vs, exist_ok=True)
env = {'THESIS_ROOT': root, 'PYTHONWARNINGS': 'ignore'}
if cache:
    env['DOCTR_CACHE_DIR'] = cache
cli_in, panel, out = (os.path.join(pkg, 'CLI input'), os.path.join(pkg, 'Panel file'), os.path.join(pkg, 'CLI output'))


def cfg(name, program, args, task=None):
    c = dict(name=name, type='debugpy', request='launch', program='${workspaceFolder}/' + program, args=args,
             python=py, cwd='${workspaceFolder}', env=env, console='integratedTerminal', justMyCode=True)
    if task:
        c['preLaunchTask'] = task
    return c


launch = dict(version='0.2.0', configurations=[
    cfg('1 CLI: redact the PDFs in CLI input', 'scripts/pipeline/redact_cli.py', [cli_in, '--out', os.path.join(out, 'vscode_demo')], 'guard: CLI input'),
    cfg('2 CLI: redact the panelist file (Panel file folder)', 'scripts/pipeline/redact_cli.py', [panel, '--out', os.path.join(out, 'vscode_panel')], 'guard: panel file'),
    cfg('3 Web demo (V2, names kept)', 'scripts/demo/demo_server.py', []),
])
tasks = dict(version='2.0.0', tasks=[
    dict(label='guard: CLI input', type='process', command=py, args=[guard, cli_in, os.path.join(out, 'vscode_demo')], options=dict(env=env), problemMatcher=[]),
    dict(label='guard: panel file', type='process', command=py, args=[guard, panel, os.path.join(out, 'vscode_panel')], options=dict(env=env), problemMatcher=[]),
])
settings = {'python.defaultInterpreterPath': py, 'files.readonlyInclude': {'scripts/**': True}}
for n, d in [('launch.json', launch), ('tasks.json', tasks), ('settings.json', settings)]:
    json.dump(d, open(os.path.join(vs, n), 'w', encoding='utf-8'), indent=2)
print('VS Code run configurations written for', py)
