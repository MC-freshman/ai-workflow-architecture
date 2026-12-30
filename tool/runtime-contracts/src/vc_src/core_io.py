"""Static contract checks only. No execution, runtime persistence or recovery."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent

SAFE_INTEGER = 9007199254740991

def canonical_bytes(value):

    def check(item):
        if item is None or isinstance(item, bool):
            return
        if isinstance(item, int):
            if abs(item) > SAFE_INTEGER:
                raise ValueError('integer outside portable range')
        elif isinstance(item, str):
            item.encode('utf-8', errors='strict')
        elif isinstance(item, list):
            for child in item:
                check(child)
        elif isinstance(item, dict):
            for (key, child) in item.items():
                if not isinstance(key, str):
                    raise ValueError('object key is not a string')
                check(key)
                check(child)
        else:
            raise ValueError('floats and non-JSON values are forbidden')
    check(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')

def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()

STRICT_NUMBER = re.compile('-?(?:0|[1-9][0-9]*)(?:[0-9a-zA-Z+._-]*[0-9a-zA-Z._-])?', re.ASCII)

BAD_CONSTANT = re.compile('NaN|Infinity')

def _pointer(text, index):
    """JSON-ish path of the value at `index`, found by walking the raw text once."""
    (frames, i, n) = ([], 0, len(text))
    while i < index:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < n:
                if text[j] == chr(92):
                    j += 2
                    continue
                if text[j] == '"':
                    break
                j += 1
            k = j + 1
            while k < n and text[k] in ' ' + chr(9) + chr(13) + chr(10):
                k += 1
            if frames and frames[-1][0] == 'o' and (k < n) and (text[k] == ':'):
                frames[-1][1] = text[i + 1:j]
            i = j + 1
            continue
        if ch == '{':
            frames.append(['o', None])
        elif ch == '[':
            frames.append(['a', 0])
        elif ch in '}]':
            if frames:
                frames.pop()
        elif ch == ',':
            if frames and frames[-1][0] == 'a':
                frames[-1][1] += 1
            elif frames and frames[-1][0] == 'o':
                frames[-1][1] = None
        i += 1
    parts = [str(f[1]) if f[0] == 'a' else f[1] or '' for f in frames]
    return '/' + '/'.join((x for x in parts if x))

def _violation(text, name, match, kind):
    raise ValueError(kind + ' JSON number/constant at ' + _pointer_of(text, name, match.start()))

def _pointer_of(text, name, index):
    line = text.count('\n', 0, index) + 1
    column = index - (text.rfind('\n', 0, index) + 1) + 1
    return name + ' at line ' + str(line) + ', column ' + str(column) + ' (offset ' + str(index) + '), json path ' + _pointer(text, index) + ', value ' + repr(text[index:index + 24].split(',')[0].split('}')[0].split(']')[0].strip())

def strict_loads(text, name='<in-memory>'):
    scan = json.JSONDecoder()
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            try:
                (_, end) = scan.raw_decode(text, i)
            except ValueError:
                end = i + 1
            i = max(end, i + 1)
            continue
        if ch in '{[':
            depth += 1
        elif ch in '}]':
            depth = max(0, depth - 1)
        elif ch.isdigit() or (ch == '-' and i + 1 < n and text[i + 1].isdigit()) or BAD_CONSTANT.match(text, i):
            if BAD_CONSTANT.match(text, i):
                token = BAD_CONSTANT.match(text, i)
                _violation(text, name, token, 'non-finite')
            number = STRICT_NUMBER.match(text, i)
            literal = number.group() if number else ''
            if '.' in literal or 'e' in literal.lower():
                _violation(text, name, number, 'non-integer')
            i += max(1, len(literal))
            continue
        i += 1
    return _strict_parse(text)

def _strict_parse(text):

    def pairs(items):
        result = {}
        for (key, value) in items:
            if key in result:
                raise ValueError('duplicate JSON property: ' + key)
            result[key] = value
        return result

    def forbidden(value):
        raise ValueError('non-integer JSON number: ' + value)
    return json.loads(text, object_pairs_hook=pairs, parse_float=forbidden, parse_constant=forbidden)

def strict_load(path):
    return strict_loads(path.read_text(encoding='utf-8'), name=str(path))

def file_record(path, content):
    raw = content.encode('utf-8')
    return {'path': path, 'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw)}
