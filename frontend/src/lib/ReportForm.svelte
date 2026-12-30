<!--
	Add or edit a report, on a case page (`person` given) or from the reports
	list (the case is picked first).
-->
<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { createReport, getReport, getReports, updateReport } from '$lib/api';
	import { createOnce } from '$lib/createOnce';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import FailedLinks from '$lib/FailedLinks.svelte';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import PersonPicker from '$lib/PersonPicker.svelte';
	import ReportFields from '$lib/ReportFields.svelte';
	import {
		addLinks,
		changedReportFields,
		dropBlankRows,
		emptyReport,
		hasPrivateReportFields,
		newReportPayload,
		REPORT_FIELD_KEYS,
		reportFromApi,
		reportProblems,
		rowFieldKeys,
		saveSources,
		storedSources,
		type FailedLink,
	} from '$lib/reportForm';
	import Skeleton from '$lib/Skeleton.svelte';
	import type { Report } from '$lib/types';

	interface Props {
		/** The case this report belongs to; without it a picker is shown. */
		person?: { id: number; name: string };
		/** Edit this report instead of adding one. */
		reportId?: number | null;
		canMarkSensitive: boolean;
		onSuccess: (report: Report) => void;
		onCancel: () => void;
		/** True while there is text that would be lost. */
		dirty?: boolean;
	}
	let {
		person,
		reportId = null,
		canMarkSensitive,
		onSuccess,
		onCancel,
		dirty = $bindable(false),
	}: Props = $props();

	let personId = $state<number | null>(untrack(() => person?.id ?? null));
	let form = $state(emptyReport());
	let loaded = $state(emptyReport());
	let stored: Report | null = null;

	let stage = $state<'loading' | 'failed' | 'ready'>('loading');
	let loadError = $state('');
	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	let saved = $state<Report | null>(null);
	let failedLinks = $state<FailedLink[]>([]);

	$effect(() => {
		dirty = stage === 'ready' && !saved && JSON.stringify(form) !== JSON.stringify(loaded);
	});

	let token = 0;
	async function load(id: number | null) {
		const mine = ++token;
		failure = null;
		saved = null;
		if (id === null) {
			form = emptyReport();
			loaded = emptyReport();
			stage = 'ready';
			return;
		}
		stage = 'loading';
		try {
			const report = await getReport(id);
			if (mine !== token) return;
			if (person && report.person !== person.id) {
				loadError = 'This report belongs to another case.';
				stage = 'failed';
			} else if (!hasPrivateReportFields(report)) {
				loadError = 'You have been signed out, so the private part of this report could not be read. Log in and try again.';
				stage = 'failed';
			} else {
				personId = report.person;
				stored = report;
				form = reportFromApi(report);
				loaded = reportFromApi(report);
				stage = 'ready';
			}
		} catch (e) {
			const described = await describeFailure(e, 'load');
			if (mine !== token) return;
			loadError = described.message;
			stage = 'failed';
		}
	}
	$effect(() => {
		void load(reportId);
	});

	const reportOnce = createOnce<Record<string, unknown>, Report>(
		createReport,
		async (body) => {
			const answer = await getReports({ person: String(body.person), ordering: '-created_at' });
			const rows = Array.isArray(answer) ? answer : answer.results;
			return rows.find((row) => row.narrative === body.narrative);
		},
		async (found, { person: _person, sources: _sources, ...values }) => {
			await updateReport(found.id, values);
			await saveSources(found.id, form.sources, storedSources(found));
		},
	);

	async function save() {
		if (saving) return;
		dropBlankRows(form);
		const problems = reportProblems(form);
		if (personId === null) problems.person = 'Choose the case this report belongs to.';
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		failure = null;
		saving = true;
		try {
			if (reportId !== null) {
				const changes = changedReportFields(form, loaded);
				if (Object.keys(changes).length > 0 || !stored) stored = await updateReport(reportId, changes);
				loaded = { ...$state.snapshot(form), sources: loaded.sources };
				await saveSources(reportId, form.sources, loaded.sources);
				const report = stored;
				saved = report;
				onSuccess(report);
				return;
			}
			const report = await reportOnce.create({ person: personId, ...newReportPayload(form) });
			failedLinks = await addLinks(form.links, { person: report.person, report: report.id });
			saved = report;
			if (failedLinks.length === 0) onSuccess(report);
		} catch (e) {
			failure = await describeFailure(e);
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}
</script>

{#if stage === 'loading'}
	<div role="status" aria-label="Loading the report"><Skeleton variant="card" /></div>
{:else if stage === 'failed'}
	<ErrorCard title="The report could not be opened" message={loadError} retry={() => load(reportId)} />
	<button type="button" class="btn btn-secondary" onclick={onCancel}>Back</button>
{:else if saved && failedLinks.length > 0}
	{@const report = saved}
	<FailedLinks
		saved={{ person: report.person, report: report.id }}
		bind:failed={failedLinks}
		savedText="The report is saved."
		continueLabel="Continue without them"
		onContinue={() => onSuccess(report)}
	/>
{:else}
	<form bind:this={formEl} onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
		{#if !person && reportId === null}
			<section class="form-section">
				<PersonPicker
					label="Case"
					inputId="report-person"
					value={personId}
					onChange={(id) => (personId = id)}
					error={errors.person}
				/>
			</section>
		{/if}

		<ReportFields
			bind:form
			{errors}
			title={reportId === null ? 'New report' : 'Report'}
			{canMarkSensitive}
			withLinks={reportId === null}
			privateIsFixed={reportId !== null && loaded.is_private && !canMarkSensitive}
		/>
		{#if reportId !== null}
			<p class="field-help">
				The photos, files and links of this report are changed on
				<a href="{base}/persons/{personId}">the case page</a>.
			</p>
		{/if}

		<FormErrorBanner {failure} shownFields={['person', ...REPORT_FIELD_KEYS, ...rowFieldKeys(form)]} />
		<div class="form-actions">
			<p class="form-actions-note">
				{form.is_private
					? 'This report stays private: only the team can read it.'
					: 'Everyone who can open the case can read this report. The reporter’s name and contact stay private.'}
			</p>
			<button type="submit" class="btn" disabled={saving}>
				{#if saving}<span class="spinner" aria-hidden="true"></span> Saving…
				{:else}{reportId === null ? 'Add report' : 'Save changes'}{/if}
			</button>
			<button type="button" class="btn btn-secondary" onclick={onCancel} disabled={saving}>Cancel</button>
		</div>
	</form>
{/if}
