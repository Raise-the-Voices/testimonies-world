import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { STATUS_VALUES, statusLabels } from './StatusBadge.svelte';

describe('case statuses', () => {
	it('match the backend, wording included', () => {
		const models = readFileSync('../backend/cases/models.py', 'utf8');
		const block = /class Status\(models\.TextChoices\):([\s\S]*?)\n    class /.exec(models)![1];
		const backend = [...block.matchAll(/[=(]\s*'(\w+)', '([^']+)'/g)].map(([, value, label]) => [value, label]);
		expect(backend.length).toBeGreaterThan(10);
		const lower = (rows: string[][]) => Object.fromEntries(rows.map(([k, v]) => [k, v.toLowerCase()]));
		expect(lower(STATUS_VALUES.map((v) => [v, statusLabels[v]]))).toEqual(lower(backend));
	});
});
