<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { createPerson, getPerson, getPersons, updatePerson, updateReport } from '$lib/api';
	import { CATEGORIES_FAILED, loadCategories } from '$lib/categories';
	import { createOnce, sameBody } from '$lib/createOnce';
	import FailedLinks from '$lib/FailedLinks.svelte';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import Icon from '$lib/Icon.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import {
		emptyPerson,
		newPersonPayload,
		PERSON_FIELD_KEYS,
		personProblems,
		type Portrait,
	} from '$lib/personForm';
	import PersonFields from '$lib/PersonFields.svelte';
	import ReportFields from '$lib/ReportFields.svelte';
	import {
		addLinks,
		dropBlankRows,
		emptyReport,
		newReportPayload,
		onlyKnown,
		REPORT_FIELD_KEYS,
		reportProblems,
		restoreReport,
		rowFieldKeys,
		saveSources,
		storedSources,
		type FailedLink,
	} from '$lib/reportForm';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import { clearDraft, draftPayload, formatDraftAge, loadDraft, saveDraft } from '$lib/submitDraft';
	import { sessionChanged } from '$lib/signOut';
	import { showToast } from '$lib/toast';
	import type { Person, PersonCategory, Report } from '$lib/types';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let allowed = $derived(isVolunteer(currentUser));
	let advocate = $derived(isAdvocate(currentUser));
	let draftKey = $derived(allowed ? currentUser.id : undefined);

	let person = $state(emptyPerson());
	let portrait = $state<Portrait>({ file: null, removed: false });
	let report = $state(emptyReport());

	let categories = $state<PersonCategory[]>([]);
	let categoriesError = $state('');

	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	/** Set once the case exists; from then on only links can still fail. */
	let saved = $state<{ person: number; report: number } | null>(null);
	let failedLinks = $state<FailedLink[]>([]);

	/** Report fields are asked about under their own names on the page. */
	const reportKey = (key: string) =>
		key.startsWith('report.') ? key.slice('report.'.length) : key;

	// --- Draft -----------------------------------------------------------

	const blank = JSON.stringify([emptyPerson(), emptyReport()]);
	let start = blank;
	let draftSavedAt = $state<string | null>(null);
	let draftBlocked = $state(false);
	let restored = $state(false);
	let restoredFor: number | undefined;
	let timer: ReturnType<typeof setTimeout> | undefined;

	const current = () => JSON.stringify([person, report]);
	const dirty = () => !saved && (current() !== start || portrait.file !== null);

	// Runs before the first save, so an empty form can never replace a draft.
	$effect(() => {
		if (!draftKey || restoredFor === draftKey) return;
		restoredFor = draftKey;
		untrack(() => {
			const draft = loadDraft(draftKey);
			if (!draft || current() !== blank) return;
			person = { ...emptyPerson(), ...onlyKnown(draft.payload.person, emptyPerson()) };
			report = restoreReport(draft.payload.report);
			start = current();
			draftSavedAt = draft.savedAt;
			restored = true;
		});
	});

	$effect(() => {
		const now = current();
		const payload = draftPayload($state.snapshot(person), $state.snapshot(report));
		clearTimeout(timer);
		if (!draftKey || $sessionChanged || saved || now === blank || now === start) return;
		restored = false;
		timer = setTimeout(() => {
			draftBlocked = !saveDraft(draftKey, payload);
			if (!draftBlocked) draftSavedAt = new Date().toISOString();
		}, 1500);
	});
	onDestroy(() => clearTimeout(timer));

	function discardDraft() {
		if (!confirm('Clear the form and delete the draft?')) return;
		clearTimeout(timer);
		clearDraft(draftKey);
		person = emptyPerson();
		portrait = { file: null, removed: false };
		report = emptyReport();
		start = blank;
		draftSavedAt = null;
		restored = false;
		failure = null;
	}

	warnBeforeLeaving(dirty);

	$effect(() => {
		if (!allowed) return;
		loadCategories()
			.then((rows) => (categories = rows))
			.catch(() => (categoriesError = CATEGORIES_FAILED));
	});

	// --- Submit ----------------------------------------------------------

	type SavedCase = Person & { report_id?: number | null; report?: Report };
	type CaseBody = { fields: Record<string, unknown>; report: Record<string, unknown>; photo: File | null };

	function sendCase({ fields, report, photo }: CaseBody): Promise<SavedCase> {
		if (!photo) return createPerson({ ...fields, report });
		const body = new FormData();
		for (const [key, value] of Object.entries(fields))
			for (const item of Array.isArray(value) ? value : [value]) body.append(key, String(item));
		body.append('report', JSON.stringify(report));
		body.append('profile_image', photo);
		return createPerson(body);
	}

	/** The case an earlier attempt saved without its answer reaching us. */
	async function findCase({ fields, report }: CaseBody): Promise<SavedCase | undefined> {
		const { results } = await getPersons({ name: String(fields.name), ordering: '-created_at' });
		for (const row of results.filter((r) => r.name === fields.name)) {
			const found = await getPerson(row.id);
			const same = found.reports?.find((r) => r.narrative === report.narrative);
			if (same) return { ...found, report_id: same.id, report: same };
		}
		return undefined;
	}

	const caseOnce = createOnce(sendCase, findCase, async (found, { fields, report: text, photo }, sent) => {
		const newPhoto = !sent || !sameBody(photo, sent.photo);
		await updatePerson(found.id, newPhoto && !photo ? { ...fields, profile_image: null } : fields);
		if (newPhoto && photo) {
			const body = new FormData();
			body.append('profile_image', photo);
			await updatePerson(found.id, body);
		}
		if (!found.report) return;
		const { sources: _sources, ...values } = text;
		await updateReport(found.report.id, values);
		await saveSources(found.report.id, report.sources, storedSources(found.report));
	});

	async function submit() {
		if (saving) return;
		dropBlankRows(report);
		const problems = { ...personProblems(person), ...reportProblems(report) };
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		failure = null;
		saving = true;
		try {
			const fields = newPersonPayload(person);
			if (!advocate) delete fields.is_published;
			const created = await caseOnce.create({
				fields,
				report: newReportPayload(report),
				photo: portrait.file,
			});
			clearTimeout(timer);
			clearDraft(draftKey);
			saved = { person: created.id, report: created.report_id ?? 0 };
			failedLinks = await addLinks(report.links, saved);
			if (failedLinks.length === 0) await openCase();
		} catch (e) {
			const described = await describeFailure(e);
			failure = {
				...described,
				fieldErrors: Object.fromEntries(
					Object.entries(described.fieldErrors).map(([key, message]) => [reportKey(key), message]),
				),
			};
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}

	async function openCase() {
		if (!saved) return;
		showToast('The case is saved.', { variant: 'success' });
		await goto(`${base}/persons/${saved.person}`, { replaceState: true });
	}
</script>

<svelte:head>
	<title>Submit a case — Testimonies.world</title>
	<meta name="description" content="Document someone facing oppression, so their case is not forgotten." />
</svelte:head>

<div>
	{#if !allowed}
		<LoginRequired message="You must be logged in as a volunteer to submit cases." />
	{:else if saved}
		<h1>Submit a case</h1>
		{#if failedLinks.length > 0}
			<FailedLinks
				{saved}
				bind:failed={failedLinks}
				savedText="The case is saved."
				continueLabel="Open the case without them"
				onContinue={openCase}
			/>
		{:else}
			<p role="status">
				The case is saved. <a href="{base}/persons/{saved.person}">Open the case</a>
			</p>
		{/if}
	{:else}
		<header class="form-header">
			<div class="form-title-row">
				<h1>Submit a case</h1>
				<div class="draft-status">
					{#if draftBlocked}
						<span class="draft-error" role="status">This browser does not allow drafts to be saved.</span>
					{:else if draftSavedAt}
						<span class="muted" role="status">
							{restored ? 'Draft restored, saved' : 'Draft saved'}
							{formatDraftAge(draftSavedAt)}, without private answers
						</span>
						<button
							type="button"
							class="row-action row-action-danger"
							data-testid="submit-discard-draft"
							onclick={discardDraft}>Discard draft</button
						>
					{/if}
				</div>
			</div>
			<p class="form-intro">
				Only the name, the country, what happened and the source type are required. Everything else can
				be added later.
			</p>
		</header>

		<div class="form-narrow">
			<form bind:this={formEl} onsubmit={(e) => { e.preventDefault(); submit(); }} novalidate>
				<PersonFields
					bind:form={person}
					bind:portrait
					{errors}
					{categories}
					{categoriesError}
					canPublish={advocate}
				/>
				<ReportFields bind:form={report} {errors} title="First report" canMarkSensitive={advocate} />

				<FormErrorBanner
					{failure}
					shownFields={[...PERSON_FIELD_KEYS, ...REPORT_FIELD_KEYS, ...rowFieldKeys(report)]}
				/>
				<div class="form-actions">
					<div class="form-actions-note">
						{#if advocate && !person.is_published}
							<p>This case will not be public. Only the team can open it.</p>
						{:else}
							<p>
								<strong>This case becomes public as soon as you submit it.</strong>
								{report.is_private ? 'Its first report stays private.' : 'So does its first report.'}
							</p>
						{/if}
						<p>
							<span class="private-mark"><Icon name="lock" size={15} /> Never public:</span>
							legal name, precise location, medical notes, the reporter’s name and contact.
						</p>
					</div>
					<button type="submit" class="btn" disabled={saving}>
						{#if saving}<span class="spinner" aria-hidden="true"></span> Saving…{:else}Submit case{/if}
					</button>
				</div>
			</form>
		</div>
	{/if}
</div>

<style>
	.form-title-row,
	.draft-status {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0 1.25rem;
	}
	.draft-status {
		min-height: 44px;
	}
	.draft-error {
		color: var(--color-danger);
		font-weight: 700;
	}
	.form-actions-note p {
		margin: 0 0 0.4rem;
	}
</style>
