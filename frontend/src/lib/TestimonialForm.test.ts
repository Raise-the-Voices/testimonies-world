// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import TestimonialForm from './TestimonialForm.svelte';
import { navigationCalls } from '../test-stubs/app-navigation';
import { refuse, rows, stubServer, type Sent } from '../test-stubs/server';

const type = (id: string, value: string) =>
	fireEvent.input(document.getElementById(id)!, { target: { value } });
async function fill() {
	render(TestimonialForm, { props: { canNameSource: false } });
	await type('title', 'Detention in Erbil');
	await type('country', 'Iraq');
	await type('summary', 'A student was held for three weeks.');
	await type('narrative', 'They came at night, asked for her papers and drove away with her without a word.');
}
const press = async (name: RegExp) => fireEvent.click(await screen.findByRole('button', { name }));

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
	navigationCalls.length = 0;
});

describe('writing a testimonial', () => {
	it('keeps one draft when sending it for review fails and is tried again', async () => {
		await fill();
		let submits = 0;
		const calls = stubServer({
			'POST /testimonials/4/submit/': () => (submits++ ? { id: 4 } : refuse(500, {})),
			'POST /testimonials/': { id: 4 },
			'PATCH /testimonials/4/': { id: 4 },
		});
		await press(/Submit for review/);
		await screen.findByText(/It is saved as a draft, but it was not sent for review/);
		await press(/Submit for review/);
		await waitFor(() => expect(navigationCalls).toContain('/testimonials/4'));
		expect(calls.filter((c) => c.method === 'POST' && c.path === '/testimonials/')).toHaveLength(1);
	});

	it('finds the draft whose answer was lost instead of writing a second one', async () => {
		await fill();
		let created: Record<string, unknown> = {};
		const calls = stubServer({
			'POST /testimonials/': ({ body }: Sent) => ((created = body as Record<string, unknown>), null),
			'GET /testimonials/': () => rows({ id: 4, ...created }),
			'PATCH /testimonials/4/': { id: 4 },
		});
		await press(/Save as draft/);
		await screen.findByText(/Your answers are still on this page/);
		await press(/Save as draft/);
		await waitFor(() => expect(navigationCalls).toContain('/testimonials/4'));
		expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
	});

	it('shows a missing answer at its field', async () => {
		stubServer({});
		render(TestimonialForm, { props: { canNameSource: false } });
		await press(/Save as draft/);
		await waitFor(() => expect(document.activeElement?.id).toBe('title'));
		expect(document.getElementById('narrative')!.getAttribute('aria-invalid')).toBe('true');

		await type('title', 'Now');
		expect(document.getElementById('title-error')).toBeNull();
		await press(/Save as draft/);
		await waitFor(() => expect(document.getElementById('title-error')?.textContent).toContain('5 characters'));
	});
});
