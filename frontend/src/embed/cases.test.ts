// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { loadEmbed, mount } from './helpers';

const ATTRS = { 'data-up': 'https://up.test/', 'data-app': 'https://app.test' };

function entry(over: Record<string, unknown> = {}) {
	return {
		id: 7,
		display_name: 'A. Person',
		status: 'detained',
		status_label: 'Detained',
		location: { display: 'Cairo', country: 'EG' },
		days_since_last_report: 94,
		severity: 'warn',
		withheld: false,
		adopted_by_me: false,
		adopter_name: null,
		adoption_expires_on: null,
		...over
	};
}

describe('cases-watchdog', () => {
	beforeAll(() => loadEmbed('cases.js'));
	beforeEach(() => {
		document.body.textContent = '';
	});

	it('reads {count, entries} from its own backend with the session', async () => {
		const { host, calls } = await mount('cases-watchdog', ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry()] }
		});
		expect(calls[0][0]).toBe('https://up.test/api/persons/attention/');
		expect((calls[0][1] as RequestInit).credentials).toBe('include');
		expect(host.querySelector('a.cases-name')?.getAttribute('href')).toBe(
			'https://app.test/persons/7'
		);
		expect(host.textContent).toContain('Detained, Cairo');
		expect(host.textContent).toContain('94 days since last report');
	});

	it('uses the severity the server sent', async () => {
		const { host } = await mount('cases-watchdog', ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ severity: 'serious' })] }
		});
		expect(host.querySelector('.cases-stale')?.className).toContain('cases-serious');
	});

	it('shows a case with no report as "No report yet", serious', async () => {
		const { host } = await mount('cases-watchdog', ATTRS, {
			ok: true,
			body: {
				count: 1,
				entries: [entry({ days_since_last_report: null, severity: 'ok' })]
			}
		});
		const stale = host.querySelector('.cases-stale');
		expect(stale?.textContent).toBe('No report yet');
		expect(stale?.className).toContain('cases-serious');
	});

	it('says who is following, when someone is', async () => {
		const { host } = await mount('cases-watchdog', ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry({ adopter_name: 'Sam' })] }
		});
		expect(host.querySelector('.cases-following')?.textContent).toBe('Sam is following');
	});

	it('says nothing about following when no one is', async () => {
		const { host } = await mount('cases-watchdog', ATTRS, {
			ok: true,
			body: { count: 1, entries: [entry()] }
		});
		expect(host.querySelector('.cases-following')).toBeNull();
	});

	it('writes a name as text, not markup', async () => {
		const { host } = await mount('cases-watchdog', ATTRS, {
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
		['network error', new Error('down')],
		['no entries', { ok: true, body: { count: 0, entries: [] } }]
	] as const)('hides on %s', async (_n, response) => {
		const { host } = await mount('cases-watchdog', ATTRS, response as never);
		expect(host.hidden).toBe(true);
		expect(host.textContent).toBe('');
	});
});
