"""Opt-in single-module diagnostics, using ordinary Lake module/plugin targets."""
import json
import os
from pathlib import Path
import subprocess
import time

from .profile import report


def profile(project, source, output, memory, sort):
    if memory<=0: raise ValueError('memory must be positive')
    source = (project/source).resolve()
    if not source.is_relative_to(project) or source.suffix!='.lean':
        raise ValueError('profile source must be a Lean file inside the project')
    output.mkdir(parents=True, exist_ok=False)
    tools = Path(__file__).resolve().parent.parent
    # Lake handles the monitor's native C library and import artifacts.
    plugin = subprocess.check_output(['lake', 'query', '+BuildMonitor:dynlib'], cwd=tools, text=True).strip()
    rss_library = subprocess.check_output(['lake', 'query', 'rss:shared'], cwd=tools, text=True).strip()
    env = os.environ.copy()
    env['LEAN_BUILDTOOLS_EVENTS'] = str(output/'events-0.jsonl')
    start = time.monotonic()
    # lake lean builds imports and profiles only the requested elaboration.
    command = ['lake', 'lean', str(source), '--', f'-M{memory}', f'--load-dynlib={rss_library}', f'--plugin={plugin}']
    code = subprocess.run(command, cwd=project, env=env).returncode
    (output/'build.json').write_text(json.dumps(dict(command=command,returncode=code,
        elapsed_s=time.monotonic()-start, memory_mib=memory,
        scope='single source; monitor synchronizes elaboration for attribution'),indent=2)+'\n')
    report(output, project, sort=sort)
    return code
