// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, waitFor } from '@testing-library/svelte';

vi.mock('$app/paths', () => ({ base: '/testimonies', assets: '' }));
import RelatedCases from './RelatedCases.svelte';

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

// jsdom has no animations.
vi.mock('./motion', () => ({ fade: () => ({ duration: 0 }) }));

it('lists related cases with links under the base path', async () => {
	vi.stubGlobal(
		'fetch',
		vi.fn(async () =>
			Response.json([{ id: 7, name: 'Salt & Pepper', country: 'Iraq', current_status: 'detained' }]),
		),
	);
	const { container } = render(RelatedCases, { props: { personId: 1 } });
	await waitFor(() => expect(container.querySelector('a.related-card')).not.toBeNull());
	const link = container.querySelector('a.related-card')!;
	expect(link.getAttribute('href')).toBe('/testimonies/persons/7');
	expect(link.textContent).toContain('Salt & Pepper');
});
