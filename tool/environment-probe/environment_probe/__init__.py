"""environment-probe 0.1.0.

P7 probe capture (5 keys, platform-private state, three triggers, fixture mode),
P8 drift rule lane (impact none/notice/blocking, latest record only, first look never judged),
P8b model lane (expected vs actual, read-only, suspected wording, one-line notice or
CAPABILITY_UNAVAILABLE + reason), P8c failure handling (four approval actions,
auto re-render trial, re-probe trial, local status query).

Every write goes under an explicit platform-private state dir (``--state-dir``, default
``~/.environment-probe``); a path inside a ``share`` area is refused. Python 3.9 stdlib only.
"""

__version__ = "0.1.0"