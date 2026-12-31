// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { compile } from 'svelte/compiler';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import MediaImage from './MediaImage.svelte';

const props = { src: 'https://example.org/a.jpg', alt: 'A' };

beforeEach(() => {
	Element.prototype.animate ??= () => ({ cancel() {}, finish() {} }) as unknown as Animation;
});
afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('MediaImage', () => {
	it('shows a link when the picture fails later, and tries again for another address', async () => {
		const { rerender } = render(MediaImage, { props });
		await fireEvent.error(screen.getByTestId('media-image'));
		expect((await screen.findByTestId('media-fallback')).textContent).toContain('example.org');
		await rerender({ ...props, src: 'https://example.org/b.jpg' });
		expect(screen.getAllByTestId('media-image').at(-1)!.getAttribute('src')).toBe('https://example.org/b.jpg');
	});

	it('notices a picture that failed before the page came alive', async () => {
		vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(true);
		vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(0);
		render(MediaImage, { props });
		expect(await screen.findByTestId('media-fallback')).toBeTruthy();
	});

	it('asks no picture of a site that serves only pages', () => {
		render(MediaImage, { props: { ...props, src: 'https://x.com/i/status/1/photo/1' } });
		expect(screen.queryByTestId('media-image')).toBeNull();
	});
});

/** Svelte turns such listeners into attributes, which the content policy blocks. */
describe('server-rendered HTML', () => {
	// Drawn in the browser only: the card opens in a dialog.
	const BROWSER_ONLY = ['/src/lib/CaseInfoCard.svelte'];
	const files = Object.keys(import.meta.glob(['/src/lib/**/*.svelte', '/src/routes/**/*.svelte']));

	it('has no onload or onerror attribute', () => {
		expect(files.length).toBeGreaterThan(50);
		const found = files.filter((file) => {
			const source = readFileSync(`.${file}`, 'utf8');
			return /\bon(load|error)="this/.test(
				compile(source, { generate: 'server', filename: file }).js.code.replaceAll('\\"', '"'),
			);
		});
		expect(found.filter((file) => !BROWSER_ONLY.includes(file))).toEqual([]);
	});
});
