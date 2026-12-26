<!--
  /persons/{id}/report — Per-case "Add Report" page.

  Wraps the shared ReportForm component (same one used by the
  /reports modal). The page's only jobs are:
    - load the Person from the URL (passed into ReportForm via `person` prop)
    - derive edit-mode ?id= (passed into ReportForm via `reportId` prop)
    - after a successful save, redirect to the case page (replaceState
      so Back doesn't return to a stale form)
    - gate access to volunteers+
    - show auth-gate / loading skeleton / form-error states that
      ReportForm can't know about (it expects to be rendered as part
      of a parent that's already authorized)

  All form fields, validation, sources/media repeating, and submit
  logic lives in ReportForm.svelte.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import FormOutline from '$lib/FormOutline.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { drop } from '$lib/motion';
	import { onMount, untrack } from 'svelte';
	import { user, isVolunteer } from '$lib/session';
	import { getPerson, ApiError } from '$lib/api';
	import ReportForm from '$lib/ReportForm.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import { showToast } from '$lib/toast';
	import type { Report } from '$lib/types';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);

	// Person is loaded from the URL param. Refetch-guard token so a
	// slow response for /persons/X can't be clobbered by a faster one
	// for /persons/Y after navigation.
	let person = $state<{ id: number; name: string } | null>(null);
	let loadingPerson = $state(true);
	let personError = $state('');

	let loadToken = 0;
	async function load() {
		const token = ++loadToken;
		loadingPerson = true;
		personError = '';
		try {
			const p = await getPerson(page.params.id!);
			if (token !== loadToken) return;
			person = { id: p.id, name: p.name };
		} catch (e: unknown) {
			if (token !== loadToken) return;
			personError = e instanceof Error ? e.message : "Couldn't load this case.";
		} finally {
			if (token === loadToken) loadingPerson = false;
		}
	}

	$effect(() => {
		void page.params.id;
		void load();
	});

	// `?id=` in the URL → edit mode. Reactive so Back/Forward between
	// ?id=5 and ?id=7 re-hydrates the form with the right report.
	let reportId: number | null = $derived.by(() => {
		const raw = page.url.searchParams.get('id');
		if (!raw) return null;
		const n = Number(raw);
		return Number.isFinite(n) ? n : null;
	});
	let isEdit = $derived(reportId !== null);

	function onSuccess(detail: { report: Report; mediaFailures: string[] }) {
		// Fire the success toast BEFORE the navigation. The toast
		// store lives in module scope (see $lib/toast.ts) so it
		// persists across SvelteKit's goto() and renders on the
		// destination page. The toast carries the full server response
		// so the operator sees the new id + case FK + created_at — the
		// JSON viewer button reveals the full payload for debugging.
		showToast(
			isEdit ? 'Report updated.' : 'Report saved.',
			{
				variant: 'success',
				details: detail.report as unknown as Record<string, unknown>,
			},
		);
		// replaceState so Back from the case page doesn't return to a
		// stale form with the report we just saved. We surface the
		// media-partial-failures via a query param so the destination
		// page can show a banner (the page itself doesn't read query
		// state today, but we leave the option open without forcing a
		// re-render of the form).
		const q = detail.mediaFailures.length > 0 ? '?media_warnings=1' : '';
		void goto(`${base}/persons/${detail.report.person}${q}`, { replaceState: true });
	}
	function onCancel() {
		if (person === null) {
			void goto(`${base}/persons`);
			return;
		}
		void goto(`${base}/persons/${person.id}`);
	}
</script>

<svelte:head>
	<title>{isEdit ? 'Edit Report' : 'Add Report'} — {person?.name ?? 'Testimonies.world'} — Testimonies.world</title>
	<meta name="description" content="{isEdit ? 'Edit a report' : 'Add a new report'} on this case — incident, observation, or update." />
	<meta property="og:description" content="{isEdit ? 'Edit a report' : 'Add a new report'} on this case — incident, observation, or update." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="{isEdit ? 'Edit a report' : 'Add a new report'} on this case — incident, observation, or update." />
</svelte:head>

{#if loadingPerson}
	<div class="field-stack" role="status" aria-label="Loading case">
		<Skeleton variant="rect" width="60%" height="2rem" />
		<Skeleton variant="rect" width="40%" height="1rem" />
		<div class="field-stack">
			<Skeleton variant="rect" width="100%" height="2.5rem" />
			<Skeleton variant="rect" width="100%" height="2.5rem" />
			<Skeleton variant="rect" width="100%" height="8rem" />
		</div>
	</div>
{:else if personError}
	<div class="form-error form-error-server" role="alert" transition:drop>
		<span>{personError}</span>
	</div>
{:else if !isVolunteer(currentUser)}
	<LoginRequired
		title="Add a report"
		message="You must be logged in as a volunteer to add reports."
		next="/persons/{page.params.id}/report"
	/>
{:else if person}
	<header class="form-header">
		<a class="back-link" href="{base}/persons/{person.id}">Back to {person.name}</a>
		<h1>{isEdit ? 'Edit report' : 'Add a report'}</h1>
		<p class="form-intro">
			{isEdit
				? 'Only the author, an advocate, or staff can edit a report.'
				: 'What happened, when and where. Only the narrative is required.'}
		</p>
	</header>

	<div class="form-layout">
		<FormOutline
			sections={[
				['rf-sec-source', 'Source information'],
				['rf-sec-event', 'Event timeline and location'],
				['rf-sec-report', 'Report details'],
				['rf-sec-privacy', 'Privacy'],
				...(isEdit
					? []
					: ([
							['rf-sec-sources', 'Sources'],
							['rf-sec-media', 'Media'],
						] as [string, string][])),
			]}
		/>
		<ReportForm {person} {reportId} {onSuccess} {onCancel} />
	</div>
{/if}
