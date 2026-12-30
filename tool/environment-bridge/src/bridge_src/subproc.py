# -*- coding: utf-8 -*-

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import paths_client

def _parse_json_output(text):
    text = (text or '').strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    starts = []
    offset = 0
    for line in text.splitlines(True):
        stripped = line.lstrip()
        if stripped.startswith('{'):
            starts.append(offset + (len(line) - len(stripped)))
        offset += len(line)
    for pos in reversed(starts):
        try:
            (candidate, consumed) = decoder.raw_decode(text[pos:])
            if isinstance(candidate, dict) and (not text[pos + consumed:].strip()):
                return candidate
        except ValueError:
            continue
    for pos in reversed(starts):
        try:
            (candidate, _) = decoder.raw_decode(text[pos:])
            if isinstance(candidate, dict):
                return candidate
        except ValueError:
            continue
    return None

def _kill_proc_tree(proc):
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], capture_output=True, timeout=5)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass


def _run_python(script, argv, env=None, cwd=None, input_text=None, timeout=None):
    merged_env = dict(os.environ if env is None else env)
    merged_env.setdefault('PYTHONUTF8', '1')
    merged_env.setdefault('PYTHONDONTWRITEBYTECODE', '1')
    cmd = [sys.executable, '-B', str(script)] + list(argv)
    if timeout is None:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=merged_env, cwd=cwd, input=input_text)
        return (_parse_json_output(proc.stdout), proc.returncode, proc.stdout, proc.stderr)
    kwargs = {'stdin': subprocess.PIPE if input_text is not None else None, 'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE, 'text': True, 'encoding': 'utf-8', 'env': merged_env, 'cwd': cwd}
    if os.name != 'nt':
        kwargs['start_new_session'] = True
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        (out, err) = proc.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise paths_client.CliError('EXECUTION_TIMEOUT', 'downstream timed out after %ss' % timeout)
    return (_parse_json_output(out), proc.returncode, out, err)

def _kernel(argv, timeout=None):
    script = paths_client._base() / 'tool' / 'wf-kernel' / 'kernel.py'
    if not script.is_file():
        raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'wf-kernel is missing', reason='resource_unavailable')
    (answer, rc, out, err) = _run_python(script, argv, timeout=timeout)
    if answer is None:
        raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'kernel produced no JSON: ' + (err or out or '').strip()[-200:], reason='resource_unavailable')
    if rc and (not answer.get('error')) and ('verdict' not in answer):
        answer['ok'] = False
        answer['error'] = {'code': answer.get('code', 'EXECUTION_FAILED'), 'message': answer.get('message') or answer.get('reason') or 'kernel rejected'}
    return (answer, rc)

def _projector(argv, preview=None):
    script = paths_client._base() / 'tool' / 'harness-adapters' / 'projector.py'
    if not script.is_file():
        raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'harness-adapters package is missing', reason='resource_unavailable')
    (answer, rc, out, err) = _run_python(script, argv, input_text=preview)
    if answer is None:
        raise paths_client.CliError('CAPABILITY_UNAVAILABLE', 'harness-adapters returned no JSON: ' + (err or out or '').strip()[-200:], reason='resource_unavailable')
    if rc or not answer.get('ok', True):
        err_obj = answer.get('error') or {}
        raise paths_client.CliError(err_obj.get('code') or 'VERSION_CONFLICT', err_obj.get('message') or 'harness-adapters rejected', reason=err_obj.get('reason'))
    return (answer, rc)

def _render_event(doc):
    renderer = paths_client._base() / 'tool' / 'environment-renderer' / 'render.py'
    if not renderer.is_file():
        return None
    tmp = Path(tempfile.mkdtemp(prefix='bridge-render-'))
    try:
        event_file = tmp / 'event.json'
        with open(str(event_file), 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(doc, ensure_ascii=False))
        render_env = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.run([sys.executable, '-B', str(renderer), '--input', str(event_file)], capture_output=True, text=True, encoding='utf-8', env=render_env)
        text = (proc.stdout or '').strip()
        if proc.returncode != 0 or not text:
            return None
        return text
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
