// Conservative JSON Schema evolution checker for V2-P1.
// Three states only: compatible / warning / breaking. Any composition keyword,
// $ref or unknown semantic change is warning and requires manual review; it is
// never reported as compatible. The checker intentionally does not attempt a
// general JSON Schema subsumption proof.
import { isDeepStrictEqual } from 'node:util';

const UNSUPPORTED = [
  'oneOf', 'anyOf', 'allOf', 'not', 'if', 'then', 'else',
  'dependentSchemas', 'dependentRequired', 'dependencies', 'patternProperties',
  'propertyNames', 'contains', 'prefixItems', 'unevaluatedProperties',
  'unevaluatedItems'
];

function hasUnsupported(node) {
  if (!node || typeof node !== 'object' || Array.isArray(node)) return false;
  return UNSUPPORTED.some((key) => Object.hasOwn(node, key));
}

function numericConstraint(node, key) {
  return typeof node?.[key] === 'number' ? node[key] : null;
}

function narrower(next, previous, key) {
  const a = numericConstraint(previous, key);
  const b = numericConstraint(next, key);
  if (a === null || b === null) return false;
  return (key === 'minimum' || key === 'minLength' || key === 'minItems' || key === 'minProperties')
    ? b > a
    : b < a;
}

function compareNode(previous, next, path, direction, out) {
  if (previous === true || next === true) {
    if (!isDeepStrictEqual(previous, next)) out.warnings.push(`${path}: boolean schema changed`);
    return;
  }
  if (!previous || !next || typeof previous !== 'object' || typeof next !== 'object') {
    if (!isDeepStrictEqual(previous, next)) out.breaking.push(`${path}: schema keyword changed from ${JSON.stringify(previous)} to ${JSON.stringify(next)}`);
    return;
  }
  if (previous.$ref || next.$ref) {
    out.warnings.push(`${path}: $ref requires manual review`);
    return;
  }
  if (hasUnsupported(previous) || hasUnsupported(next)) {
    out.warnings.push(`${path}: composition or conditional keyword requires manual review`);
    return;
  }
  if (Object.hasOwn(previous, 'const') || Object.hasOwn(next, 'const')) {
    if (!isDeepStrictEqual(previous.const, next.const)) out.breaking.push(`${path}: const value changed`);
  }
  if (Object.hasOwn(previous, 'pattern') || Object.hasOwn(next, 'pattern')) {
    if (previous.pattern !== next.pattern) out.warnings.push(`${path}: pattern changed`);
  }
  if (Object.hasOwn(previous, 'format') || Object.hasOwn(next, 'format')) {
    if (previous.format !== next.format) out.warnings.push(`${path}: format changed`);
  }
  for (const key of ['minimum', 'maximum', 'exclusiveMinimum', 'exclusiveMaximum', 'minLength', 'maxLength', 'minItems', 'maxItems', 'minProperties', 'maxProperties']) {
    const a = numericConstraint(previous, key);
    const b = numericConstraint(next, key);
    if (a === b) continue;
    if (a === null || b === null) out.warnings.push(`${path}.${key}: bound added or removed`);
    else if (narrower(next, previous, key)) {
      if (direction === 'input') out.breaking.push(`${path}.${key}: input bound narrowed`);
      else out.warnings.push(`${path}.${key}: output bound narrowed`);
    } else out.warnings.push(`${path}.${key}: bound loosened`);
  }
  if (Object.hasOwn(previous, 'enum') || Object.hasOwn(next, 'enum')) {
    const a = Array.isArray(previous.enum) ? new Set(previous.enum) : null;
    const b = Array.isArray(next.enum) ? new Set(next.enum) : null;
    if (!a || !b) out.warnings.push(`${path}: enum added or removed`);
    else {
      for (const value of a) if (!b.has(value)) {
        if (direction === 'input') out.breaking.push(`${path}: input enum no longer accepts ${JSON.stringify(value)}`);
        else out.breaking.push(`${path}: output no longer emits ${JSON.stringify(value)}`);
      }
      for (const value of b) if (!a.has(value)) out.warnings.push(`${path}: new enum value ${JSON.stringify(value)} requires review`);
    }
  }
  const previousType = previous.type;
  const nextType = next.type;
  if (previousType !== nextType) {
    out.breaking.push(`${path}.type: changed from ${JSON.stringify(previousType)} to ${JSON.stringify(nextType)}`);
    return;
  }
  if (previousType === 'array') {
    if (previous.items || next.items) compareNode(previous.items, next.items, `${path}.items`, direction, out);
  }
  if (previousType !== 'object') return;
  const oldProps = previous.properties || {};
  const newProps = next.properties || {};
  const oldRequired = new Set(previous.required || []);
  const newRequired = new Set(next.required || []);
  for (const name of oldRequired) if (!newRequired.has(name)) out.warnings.push(`${path}.required: ${name} became optional`);
  for (const name of newRequired) if (!oldRequired.has(name)) {
    if (direction === 'input') out.breaking.push(`${path}.required: input gained required field ${name}`);
    else out.warnings.push(`${path}.required: output gained required field ${name}`);
  }
  for (const name of Object.keys(oldProps)) {
    if (!Object.hasOwn(newProps, name)) {
      if (direction === 'output') out.breaking.push(`${path}.properties: output field removed ${name}`);
      else if (next.additionalProperties === false) out.breaking.push(`${path}.properties: input field removed while additionalProperties=false (${name})`);
      else out.warnings.push(`${path}.properties: input field removed ${name}`);
      continue;
    }
    compareNode(oldProps[name], newProps[name], `${path}.properties.${name}`, direction, out);
  }
  const oldAdditional = previous.additionalProperties;
  const newAdditional = next.additionalProperties;
  if (!isDeepStrictEqual(oldAdditional, newAdditional)) {
    if (newAdditional === false) out.breaking.push(`${path}.additionalProperties: closed from ${JSON.stringify(oldAdditional)}`);
    else if (newAdditional === true || oldAdditional === false) out.warnings.push(`${path}.additionalProperties: loosened`);
    else compareNode(oldAdditional, newAdditional, `${path}.additionalProperties`, direction, out);
  }
}

export function compareSchema(previous, next, { direction = 'output' } = {}) {
  if (direction !== 'input' && direction !== 'output') throw new TypeError('direction must be input or output');
  if (!previous || typeof previous !== 'object' || Array.isArray(previous)) throw new TypeError('previous must be a schema object');
  if (!next || typeof next !== 'object' || Array.isArray(next)) throw new TypeError('next must be a schema object');
  if (isDeepStrictEqual(previous, next)) return { status: 'compatible', reasons: [], manualReview: false };
  const out = { breaking: [], warnings: [] };
  compareNode(previous, next, '$', direction, out);
  if (out.breaking.length) return { status: 'breaking', reasons: out.breaking, manualReview: true };
  if (out.warnings.length) return { status: 'warning', reasons: out.warnings, manualReview: true };
  return { status: 'compatible', reasons: [], manualReview: false };
}

export function compareSchemaPair(previous, next) {
  const input = compareSchema(previous?.input, next?.input, { direction: 'input' });
  const output = compareSchema(previous?.output, next?.output, { direction: 'output' });
  const status = input.status === 'breaking' || output.status === 'breaking'
    ? 'breaking'
    : input.status === 'warning' || output.status === 'warning' ? 'warning' : 'compatible';
  return { status, manualReview: status !== 'compatible', input, output };
}
