# -*- coding: utf-8 -*-

from pathlib import Path
import re
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from .engine_software import _EngineSoftwareMixin
from .engine_views import _EngineViewsMixin
from .engine_prepare_verify import _EnginePrepareVerifyMixin
from .engine_dispatch import _EngineDispatchMixin
from .engine_execution import _EngineExecutionMixin
from . import platform_db

class Engine(_EngineSoftwareMixin, _EngineViewsMixin, _EnginePrepareVerifyMixin, _EngineDispatchMixin, _EngineExecutionMixin):

    def __init__(self, config, fault=None):
        if not getattr(config, '_paths_resolved', False):
            from cli import _resolve_config_paths
            config = _resolve_config_paths(config)
        self.config = config
        self.runs = unlinked(config['runsRoot'])
        platform = unlinked(config['platformRoot'])
        self.runs.relative_to(platform)
        platform_name = self.config.get('platform')
        if not isinstance(platform_name, str) or not platform_name:
            platform_name = platform.name
        self.platform = platform_name
        self.c = Contracts(config['contracts'], config.get('scannerRelease'))
        self.fault = fault
        if config.get('capabilities') and Path(str(config['capabilities'])).is_file():
            try:
                declared = self.c.read(config['capabilities'])
            except Exception:
                declared = {}
            if (declared.get('checks') or {}).get('peerDispatch') and (not config.get('peerDispatcherModule')):
                raise Rejected('CAPABILITY_UNAVAILABLE', 'capabilities.checks.peerDispatch requires config.peerDispatcherModule')
            if 'permissions' in declared:
                from permissions import normalize as normalize_permissions
                normalize_permissions('platform', declared['permissions'])
        if config.get('hostEnvironmentManifest'):
            from environment_guard import verify_host
            verify_host(config['hostEnvironmentManifest'])
        _sealed = config.get('environmentManifest')
        if _sealed and (not Path(str(_sealed)).is_file()):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'config.environmentManifest names a file that does not exist: ' + str(_sealed))

    def _select_rung(self, consent):
        """§3.2: the strongest rung this run may honestly take, decided once at prepare.

        A sealed-environment rung is unavailable to a platform that declared none, and the host
        rung is unavailable without this run's own consent. A rung whose backend document cannot
        be read is skipped rather than half-trusted.
        """
        sealed = bool(self.config.get('environmentManifest'))
        for rung in self.config.get('scriptEnvironmentRungs') or []:
            if rung.get('requiresSealedEnvironment') and (not sealed):
                continue
            if rung.get('execPath') == 'host-controlled' and (not consent):
                continue
            backend = rung.get('executionBackend')
            if not backend or not Path(str(backend)).is_file():
                continue
            return rung
        return None

    def store(self, run_id):
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,100}', run_id):
            raise Rejected('UNAUTHORIZED', 'Unsafe run id')
        run_dir = relative_path(self.runs, run_id)
        return platform_db.PlatformStore(run_dir, self.c, self.runs, self.platform, unlinked(self.config['platformRoot']), self.fault)
