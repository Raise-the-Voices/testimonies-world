// @vitest-environment jsdom
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadEmbed, mount } from './helpers';

const TAG = 'rtv-my-cases';
const ATTRS = { 'data-up': 'https://up.test/', 'data-app': 'https://app.test' };

// Local-day ISO date, n days from the faked "today".
function inDays(n: number): string {
	const d = new Date(2026, 6, 10 + n);
	const p = (x: number) => String(x).padStart(2, '0');
	return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function entry(over: Record<string, unknown> = {}) {
	return {
		id: 7,
		display_name: 'A. Person',
		status: 'detained',
		status_label: 'Detained',
		location: null,
		days_since_last_report: 12,
		severity: 'ok',
		withheld: false,
		adopted_by_me: true,
		adopter_name: 'Me',
		adoption_expires_on: inDays(20),
		...over
	};
}

describe(TAG, () => {
	beforeAll(() => loadEmbed('my-cases.js'));
	beforeEach(() => {
		document.body.textContent = '';
		vi.useFakeTimers({ toFake: ['Date'] });
		vi.setSystemTime(new Date(2026, 6, 10, 15, 0, 0));
	});
	afterEach(() => vi.useRealTimers());

	it('asks for the followed cases, with the session, and only reads', async () => {
		const { calls } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry()] }
		});
		expect(calls).toHaveLength(1);
		expect(calls[0][0]).toBe('https://up.test/api/persons/attention/?adopted=1');
		const init = calls[0][1] as RequestInit;
		expect(init.credentials).toBe('include');
		expect(init.method).toBeUndefined();
	});

	it('shows name link, status, days and renew date, and no buttons', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry()] }
		});
		expect(host.querySelector('a.my-cases-name')?.getAttribute('href')).toBe(
			'https://app.test/persons/7'
		);
		expect(host.querySelector('.my-cases-status')?.textContent).toBe('Detained');
		expect(host.querySelector('.my-cases-stale')?.textContent).toBe('12 days since last report');
		expect(host.querySelector('.my-cases-renew')?.textContent).toBe('Renew by 30 Jul 2026');
		expect(host.querySelector('button, input, form')).toBeNull();
	});

	it('marks no report yet as serious', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ days_since_last_report: null, severity: 'ok' })] }
		});
		const stale = host.querySelector('.my-cases-stale');
		expect(stale?.textContent).toBe('No report yet');
		expect(stale?.className).toContain('my-cases-serious');
		expect(host.querySelector('.my-cases-dot')?.className).toContain('my-cases-serious');
	});

	it('uses the severity the server sent for the dot', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ severity: 'warn' })] }
		});
		expect(host.querySelector('.my-cases-dot')?.className).toContain('my-cases-warn');
	});

	it.each([
		[8, false],
		[7, true],
		[0, true],
		[-1, true]
	])('renew in %i days: warning is %s', async (days, warn) => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ adoption_expires_on: inDays(days) })] }
		});
		const renew = host.querySelector('.my-cases-renew');
		expect(renew?.classList.contains('my-cases-warn')).toBe(warn);
	});

	it('lists the soonest expiry first', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: {
				count: 3,
				entries: [
					entry({ id: 1, display_name: 'Late', adoption_expires_on: inDays(30) }),
					entry({ id: 2, display_name: 'Soon', adoption_expires_on: inDays(2) }),
					entry({ id: 3, display_name: 'Mid', adoption_expires_on: inDays(10) })
				]
			}
		});
		const names = [...host.querySelectorAll('.my-cases-name')].map((n) => n.textContent);
		expect(names).toEqual(['Soon', 'Mid', 'Late']);
	});

	it('writes a name as text, not markup', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ display_name: '<img src=x onerror=1>' })] }
		});
		expect(host.querySelector('img')).toBeNull();
		expect(host.textContent).toContain('<img src=x onerror=1>');
	});

	it.each([
		['401', { ok: false, status: 401 }],
		['403', { ok: false, status: 403 }],
		['404', { ok: false, status: 404 }],
		['network error', new Error('down')]
	] as const)('hides on %s', async (_n, response) => {
		const { host } = await mount(TAG, ATTRS, response as never);
		expect(host.hidden).toBe(true);
		expect(host.textContent).toBe('');
	});

	it('hides with no data-up, and makes no request', async () => {
		const { host, calls } = await mount(TAG, {}, { ok: true, body: { entries: [entry()] } });
		expect(host.hidden).toBe(true);
		expect(calls).toHaveLength(0);
	});

	it('says so, and links to the watchdog page, when there are no cases', async () => {
		const { host } = await mount(TAG, ATTRS, { ok: true, body: { count: 0, entries: [] } });
		expect(host.hidden).toBe(false);
		expect(host.querySelector('.my-cases-empty')?.textContent).toBe(
			'You are not following any case yet. Open a case that needs a voice and press \u201cAdopt this case\u201d.'
		);
		expect(host.querySelector('.my-cases-list')).toBeNull();
		const find = host.querySelector('a.my-cases-find');
		expect(find?.textContent).toBe('Find a case to follow \u2192');
		expect(find?.getAttribute('href')).toBe('https://app.test/watchdog');
	});

	it('links to the watchdog page under the list too', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry()] }
		});
		expect(host.querySelector('.my-cases-empty')).toBeNull();
		const find = host.querySelector('.my-cases-list + a.my-cases-find');
		expect(find?.getAttribute('href')).toBe('https://app.test/watchdog');
	});

	it.each([
		['empty', []],
		['full', [entry()]]
	])('leaves the link out when data-app is not a safe URL (%s)', async (_n, entries) => {
		const { host } = await mount(
			TAG,
			{ 'data-up': 'https://up.test', 'data-app': 'javascript:alert(1)//' },
			{ ok: true, body: { count: entries.length, entries } }
		);
		expect(host.hidden).toBe(false);
		expect(host.querySelector('a.my-cases-find')).toBeNull();
		expect(host.querySelector('a[href^="javascript"]')).toBeNull();
	});

	it('writes the renew date as the case page writes "Yours until"', async () => {
		const { host } = await mount(TAG, ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ adoption_expires_on: '2027-01-19' })] }
		});
		expect(host.querySelector('.my-cases-renew')?.textContent).toBe('Renew by 19 Jan 2027');
	});
});
