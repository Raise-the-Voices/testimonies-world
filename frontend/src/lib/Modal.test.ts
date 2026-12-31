// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest';
import { cleanup, render, waitFor } from '@testing-library/svelte';
import Modal from './Modal.svelte';
import { stubServer } from '../test-stubs/server';

afterEach(() => {
	cleanup();
	document.body.innerHTML = '';
});

function openFrom(html: string) {
	stubServer({});
	document.body.insertAdjacentHTML('beforeend', html);
	document.getElementById('trigger')!.focus();
	return render(Modal, { props: { open: true, title: 'Sure?', onClose: () => {} } });
}

it('gives the focus back to the button that opened it', async () => {
	const { rerender } = openFrom('<ul id="list"><li><button id="trigger">Delete</button></li></ul>');
	await rerender({ open: false });
	await waitFor(() => expect(document.activeElement?.id).toBe('trigger'));
});

it('gives it to the list when the row of that button is gone', async () => {
	const { rerender } = openFrom('<ul id="list"><li id="row"><button id="trigger">Delete</button></li></ul>');
	document.getElementById('row')!.remove();
	await rerender({ open: false });
	await waitFor(() => expect(document.activeElement?.id).toBe('list'));
});
