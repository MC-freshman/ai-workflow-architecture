# -*- coding: utf-8 -*-

import json
import sys

from . import core
from . import records

def main(argv):
    cmd = argv[1]
    try:
        if cmd == 'init':
            out = records.init(argv[2], argv[3])
        elif cmd == 'checkpoint':
            out = records.checkpoint(argv[2], argv[3], argv[4], argv[5])
        elif cmd == 'read':
            out = records.read(argv[2], argv[3] if len(argv) > 3 else None)
        elif cmd == 'commit':
            out = records.commit(argv[2], int(argv[3]), argv[4], len(argv) > 5 and argv[5] == 'unknown')
        elif cmd == 'handoff':
            out = records.handoff(argv[2], argv[3], argv[4], argv[5], argv[6] if len(argv) > 6 else None)
        else:
            raise core.Reject('INVALID_REQUEST', 'unknown command ' + cmd)
        print(json.dumps({'ok': True, 'cmd': cmd, 'result': out}, ensure_ascii=False, sort_keys=True))
        return 0
    except core.Reject as exc:
        print(json.dumps({'ok': False, 'cmd': cmd, 'code': exc.code, 'message': exc.message}, ensure_ascii=False, sort_keys=True))
        return 2

if __name__ == '__main__':
    sys.exit(main(sys.argv))
