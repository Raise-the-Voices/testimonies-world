<script lang="ts">
	import { base } from '$app/paths';
	import { onMount, untrack } from 'svelte';
	import { page } from '$app/stores';
	import { replaceState } from '$app/navigation';
	import { user, isAdvocate } from '$lib/session';
	import { allPages } from '$lib/allPages';
	import { getContacts, deleteContact } from '$lib/api';
	import Icon from '$lib/Icon.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import Banner from '$lib/Banner.svelte';
	import ConfirmModal from '$lib/ConfirmModal.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import type { PageData } from './$types';
	import type { Contact, ContactRole } from '$lib/types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);
	// Seeded from the +page.ts universal load. SSR has populated this
	// before first paint, so `loading` defaults to false (no skeleton
	// flash). If the SSR load returned an error (e.g. anonymous user
	// hitting the endpoint before the layout's session is hydrated),
	// `onMount` retries once via loadContacts().
	let contacts = $state<Contact[]>(untrack(() => data.contacts ?? []));
	let loading = $state(false);
	let error: string | null = $state<string | null>(untrack(() => data.error ?? null));
	let filterRole = $state<'' | ContactRole>('');

	// Human-readable labels per role — kept here (not in app.css) so the
	// source of truth for "what we call each role" stays in one place.
	const roleLabels: Record<ContactRole, string> = {
		family: 'Family',
		advocate: 'Advocate',
		lawyer: 'Lawyer',
		official: 'Official',
		journalist: 'Journalist',
		reporter: 'Reporter',
		other: 'Other',
	};

	// --- Top-of-page banner (saved/deleted/error from URL params) ----------
	type BannerKind = 'success' | 'error';
	let bannerMsg = $state('');
	let bannerKind = $state<BannerKind>('success');

	async function consumeUrlBanner() {
		const url = $page.url;
		const saved = url.searchParams.get('saved');
		const err = url.searchParams.get('error');
		if (saved === '1') {
			bannerKind = 'success';
			bannerMsg = 'Contact saved.';
		} else if (err) {
			bannerKind = 'error';
			bannerMsg = err;
		}
		if (saved || err) {
			const clean = new URL(url);
			clean.searchParams.delete('saved');
			clean.searchParams.delete('error');
			// $app/navigation's replaceState preserves SvelteKit's internal
			// history.state by API contract; direct history.replaceState
			// could silently drop it if a future refactor strips the arg.
			await replaceState(clean.pathname + clean.search, {});
		}
	}

	// --- Delete confirm (confirming → deleting → success | error) ----------
	// Drives a single ConfirmModal across the whole flow. The modal's
	// own Escape / focus-trap / body-scroll-lock handle the rest.
	type DeleteStage = 'confirming' | 'pending' | 'success' | 'error';
	interface DeleteToast {
		id: number;
		name: string;
		stage: DeleteStage;
		errorMessage?: string;
	}
	let deleteToast = $state<DeleteToast | null>(null);
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	function clearToastTimer() {
		if (toastTimer) {
			clearTimeout(toastTimer);
			toastTimer = null;
		}
	}

	function startDelete(id: number, name: string) {
		clearToastTimer();
		deleteToast = { id, name, stage: 'confirming' };
		bannerMsg = '';
	}

	function cancelDelete() {
		clearToastTimer();
		deleteToast = null;
	}

	async function performDelete() {
		if (!deleteToast) return;
		// D.8 — re-entrancy guard. A fast double-click on the
		// confirm button or on Retry while already in `pending`
		// would race two DELETE calls. casework has this guard
		// explicitly (cases 156-158 there); contacts didn't.
		if (deleteToast.stage === 'pending') return;
		// Allow Retry from `error` and the initial Confirm from `confirming`.
		const target = deleteToast;
		deleteToast = { ...target, stage: 'pending' };
		try {
			await deleteContact(target.id);
			contacts = contacts.filter((c) => c.id !== target.id);
			deleteToast = { ...target, stage: 'success' };
			clearToastTimer();
			toastTimer = setTimeout(() => {
				if (deleteToast?.id === target.id) deleteToast = null;
			}, 2000);
		} catch (e: unknown) {
			deleteToast = {
				...target,
				stage: 'error',
				errorMessage: e instanceof Error ? e.message : "Couldn't delete that contact.",
			};
		}
	}

	// --- Data loading -------------------------------------------------------
	async function loadContacts() {
		loading = true;
		error = null;
		try {
			const params: Record<string, string> = {};
			if (filterRole) params.role = filterRole;
			contacts = await allPages((page) => getContacts({ ...params, page: String(page) }));
		} catch (e: unknown) {
			console.error(e);
			error = e instanceof Error ? e.message : 'Failed to load contacts.';
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		void consumeUrlBanner();
		// Recovery: if SSR returned an error (e.g. anonymous SSR
		// returned 401 before the layout's session hydrated), retry
		// once now that the session cookie is in scope.
		if (data.error) void loadContacts();
	});

	// Derived body copy for the ConfirmModal across the 4 stages.
	const modalTitle = $derived(
		deleteToast?.stage === 'pending'
			? 'Deleting…'
			: deleteToast?.stage === 'success'
				? 'Contact deleted'
				: deleteToast?.stage === 'error'
					? "Couldn't delete"
					: 'Delete contact?',
	);
	const modalBody = $derived(
		deleteToast?.stage === 'pending'
			? `Removing ${deleteToast.name}…`
			: deleteToast?.stage === 'success'
				? `${deleteToast.name} has been removed.`
				: deleteToast?.stage === 'error'
					? (deleteToast.errorMessage ?? 'Something went wrong.')
					: `${deleteToast?.name ?? ''} will be removed from the list. The record is preserved internally for audit history.`,
	);
</script>

<svelte:head>
	<title>Contacts — Testimonies.world</title>
	<meta name="description" content="People involved in cases — advocates, lawyers, journalists, family members, and officials. Always private; visible only to advocates." />
	<meta property="og:description" content="People involved in cases — advocates, lawyers, journalists, family members, and officials. Always private; visible only to advocates." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="People involved in cases — advocates, lawyers, journalists, family members, and officials. Always private; visible only to advocates." />
</svelte:head>

<div class="contacts-page">
	{#if !isAdvocate(currentUser)}
		<LoginRequired
			message="You must be logged in as an advocate to view contacts."
			next="/contacts"
		/>
	{:else}
		<header class="page-header">
			<div>
				<h1>Contacts</h1>
				<p class="page-subtitle">
					People involved in cases — advocates, lawyers, journalists, family members, and
					officials. Always private; visible only to advocates.
				</p>
			</div>
			<a class="btn" href="{base}/contacts/new">+ New contact</a>
		</header>

		{#if bannerMsg}
			<Banner
				kind={bannerKind}
				message={bannerMsg}
				onDismiss={() => (bannerMsg = '')}
			/>
		{/if}

		{#if deleteToast}
			<ConfirmModal
				open
				stage={deleteToast.stage}
				title={modalTitle}
				body={modalBody}
				confirmLabel="Delete"
				cancelLabel="Cancel"
				destructive
				errorMessage={deleteToast.errorMessage}
				onConfirm={performDelete}
				onCancel={cancelDelete}
			/>
		{/if}

		<section aria-label="Contacts list">
			<div class="contacts-toolbar">
				<label class="field" for="role-filter">
					<span class="form-label">Filter by role</span>
					<select
						id="role-filter"
						bind:value={filterRole}
						onchange={loadContacts}
					>
						<option value="">All roles</option>
						{#each Object.entries(roleLabels) as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
					</select>
				</label>
				{#if !loading && contacts.length > 0}
					<span class="contacts-count" aria-label="{contacts.length} contacts">
						<strong>{contacts.length}</strong>
						contact{contacts.length === 1 ? '' : 's'}
					</span>
				{/if}
			</div>

			{#if loading}
				<div class="contacts-skeleton" aria-busy="true" role="status" aria-label="Loading contacts">
					{#each Array.from({ length: 6 }, (_, i) => i) as i (i)}
						<Skeleton variant="table-row" cols={6} />
					{/each}
				</div>
			{:else if error}
				<ErrorCard
					title="Could not load contacts"
					message={error}
					kind="network"
					retry={loadContacts}
				/>
			{:else if contacts.length === 0}
				<div class="state-card">
					<header class="empty-header">
						<span class="empty-icon" aria-hidden="true">○</span>
						<h2>No contacts{filterRole ? ' match this filter' : ' yet'}</h2>
					</header>
					<p class="empty-message">
						{#if filterRole}
							Try a different role, or
							<button type="button" class="link-btn" onclick={() => { filterRole = ''; loadContacts(); }}>
								clear the filter
							</button>.
						{:else}
							Add the first contact and they'll appear here.
						{/if}
					</p>
					<a class="btn btn-primary" href="{base}/contacts/new">+ New contact</a>
				</div>
			{:else}
				<div class="data-table-wrap">
					<table class="data-table">
						<thead>
							<tr>
								<th scope="col">Name</th>
								<th scope="col">Role</th>
								<th scope="col">Email</th>
								<th scope="col">Phone</th>
								<th scope="col">Signal</th>
								<th scope="col" class="th-actions" aria-label="Actions"></th>
							</tr>
						</thead>
						<tbody>
							{#each contacts as contact (contact.id)}
								<tr>
									<td data-label="Name" class="cell-name">{contact.name}</td>
									<td data-label="Role" class="cell-key">
										{roleLabels[contact.role] || contact.role}
									</td>
									<td data-label="Email" class:is-empty={!contact.email}>{contact.email || '—'}</td>
									<td data-label="Phone" class:is-empty={!contact.phone}>{contact.phone || '—'}</td>
									<td data-label="Signal" class="cell-labelled" class:is-empty={!contact.signal}>{contact.signal || '—'}</td>
									<td data-label="Actions" class="cell-actions">
										<a
											class="row-action"
											href="{base}/contacts/new?id={contact.id}"
											aria-label="Edit {contact.name}"
											title="Edit"
										>
											<Icon name="pencil-fill" size={18} filled />
										</a>
										<button
											type="button"
											class="row-action row-action-danger"
											aria-label="Delete {contact.name}"
											title="Delete"
											onclick={() => startDelete(contact.id, contact.name)}
										>
											<Icon name="trash-fill" size={18} filled />
										</button>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</section>
	{/if}
</div>

<style>
	.contacts-toolbar {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		justify-content: space-between;
		gap: 1rem;
		margin-bottom: 1.5rem;
	}
	.contacts-toolbar .field {
		width: min(100%, 260px);
	}
	.cell-name {
		font-weight: 700;
	}
	.data-table .cell-actions {
		padding-block: 0.25rem;
		white-space: nowrap;
	}
	.cell-actions .row-action + .row-action {
		margin-left: 1rem;
	}
</style>
