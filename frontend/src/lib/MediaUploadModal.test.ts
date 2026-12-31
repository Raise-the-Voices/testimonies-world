// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import MediaUploadModal from './MediaUploadModal.svelte';
import { refuse, stubServer } from '../test-stubs/server';

const open = (props = {}) => {
	const onSaved = vi.fn();
	render(MediaUploadModal, {
		props: { open: true, personId: 1, canMarkSensitive: false, onSaved, onClose: () => {}, ...props },
	});
	return onSaved;
};
const save = () => fireEvent.submit(document.querySelector('form')!);
const typeUrl = (value: string) =>
	fireEvent.input(document.getElementById('media-url')!, { target: { value } });

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

it('adds a restricted link unless someone chooses otherwise', async () => {
	const calls = stubServer({ 'POST /media/': { id: 8 } });
	const onSaved = open();
	await typeUrl('https://example.org/a');
	await save();
	await waitFor(() => expect(onSaved).toHaveBeenCalledWith({ id: 8 }));
	expect(calls[0].body).toMatchObject({ person: 1, visibility: 'restricted', media_type: 'link' });
	expect(screen.queryByRole('option', { name: /Sensitive/ })).toBeNull();
});

it('shows the newest message of the server, not an older one', async () => {
	let n = 0;
	stubServer({ 'POST /media/': () => refuse(400, { url: [n++ ? 'Second.' : 'First.'] }) });
	open();
	await typeUrl('https://example.org/a');
	await save();
	await screen.findByText('First.');
	await screen.findByRole('button', { name: 'Add link' });
	await save();
	await screen.findByText('Second.');
	expect(screen.queryByText('First.')).toBeNull();
});

it('does not send the address of an uploaded file', async () => {
	const media = { id: 2, media_type: 'photo', visibility: 'public', file: '/media/x.jpg', description: '' };
	const calls = stubServer({ 'PATCH /media/2/': media });
	const onSaved = open({ media });
	await save();
	await waitFor(() => expect(onSaved).toHaveBeenCalled());
	expect(calls[0].body).toEqual({ visibility: 'public', description: '' });
});
