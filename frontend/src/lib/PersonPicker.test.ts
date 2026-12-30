// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import PersonPicker from './PersonPicker.svelte';
import { stubServer } from '../test-stubs/server';

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

it('loads the name of a linked case it has not met yet', async () => {
	stubServer({ 'GET /persons/77/': { id: 77, name: 'Layla Test', country: 'Iraq' } });
	render(PersonPicker, { props: { value: 77, onChange: () => {} } });
	expect(await screen.findByText('Layla Test')).toBeTruthy();
});
