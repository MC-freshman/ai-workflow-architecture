# -*- coding: utf-8 -*-

from __future__ import annotations

import re
from datetime import datetime
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from . import core_io

def history_classification(record):
    version = record.get('schemaVersion', record.get('schema', record.get('Schema')))
    if version == 'ai-maintenance-run-lock/v1' or record.get('recordType') == 'maintenance' or record.get('purpose') == 'maintenance':
        return 'maintenance-not-executable'
    if version == 'ai-run-lock/v1':
        return 'historical-v1-read-only-information-insufficient'
    if version in ('ai-run-lock/v1.1', 'ai-run-lock/v1.2', 'ai-run-lock/v1.3', 'ai-run-lock/v1.4', 'ai-run-lock/v1.5'):
        return 'new-contract-requires-validation'
    return 'unsupported-read-only'

def validators():
    schemas = [core_io.strict_load(path) for path in sorted(core_io.ROOT.glob('*.schema.json'))]
    for schema in schemas:
        Draft202012Validator.check_schema(schema)
    registry = Registry().with_resources(((schema['$id'], Resource.from_contents(schema)) for schema in schemas))
    checker = FormatChecker()

    @checker.checks('date-time', raises=ValueError)
    def timestamp(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch('\\d{4}-\\d{2}-\\d{2}[Tt]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:[Zz]|[+-]\\d{2}:\\d{2})', value):
            return False
        datetime.fromisoformat(value.replace('Z', '+00:00').replace('z', '+00:00'))
        return True
    return {schema['$id'].rsplit('/', 1)[1]: Draft202012Validator(schema, registry=registry, format_checker=checker) for schema in schemas}
