// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import ReportForm from './ReportForm.svelte';
import { stubServer } from '../test-stubs/server';

const report = {
	id: 3,
	person: 1,
	source_type: 'news',
	source_attribution: 'A newspaper',
	reporter_name: 'Private Name',
	reporter_contact: '+1 555 0100',
	narrative: 'Two men in uniform stopped the car.',
	is_private: true,
	sources: [],
	media_files: [],
};
const open = (props = {}) => {
	const onSuccess = vi.fn();
	render(ReportForm, {
		props: { person: { id: 1, name: 'A' }, reportId: 3, canMarkSensitive: false, onSuccess, onCancel: () => {}, ...props },
	});
	return onSuccess;
};

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

describe('editing a report', () => {
	it('sends only what changed', async () => {
		const calls = stubServer({ 'GET /reports/3/': report, 'PATCH /reports/3/': report });
		const onSuccess = open();
		const box = await screen.findByDisplayValue('A newspaper');
		await fireEvent.input(box, { target: { value: 'Another newspaper' } });
		await fireEvent.submit(document.querySelector('form')!);
		await waitFor(() => expect(onSuccess).toHaveBeenCalled());
		expect(calls.at(-1)!.body).toEqual({ source_attribution: 'Another newspaper' });
	});

	it('opens no form when the private answers did not arrive', async () => {
		const { reporter_name: _n, reporter_contact: _c, ...publicPart } = report;
		stubServer({ 'GET /reports/3/': publicPart });
		open();
		await screen.findByText(/signed out/);
		expect(document.querySelector('form')).toBeNull();
	});

	it('refuses the report of another case', async () => {
		stubServer({ 'GET /reports/3/': { ...report, person: 2 } });
		open();
		await screen.findByText('This report belongs to another case.');
		expect(document.querySelector('form')).toBeNull();
	});
});
