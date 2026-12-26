<script lang="ts">
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { onMount } from 'svelte';
	import { user } from '$lib/session';
	import { getPreferences, updatePreferences, type UserPreferences } from '$lib/notification';
import Skeleton from '$lib/Skeleton.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let prefs = $state<UserPreferences>({ notify_email: true, notify_inapp: true });
	let original = $state<UserPreferences>({ notify_email: true, notify_inapp: true });
	let loading = $state(true);
	let saving = $state(false);
	let savedAt = $state<string | null>(null);
	let error = $state('');

	onMount(async () => {
		try {
			const p = await getPreferences();
			prefs = { ...p };
			original = { ...p };
		} catch (e: unknown) {
			error = e instanceof Error ? e.message : "Couldn't load preferences.";
		} finally {
			loading = false;
		}
	});

	async function save() {
		saving = true;
		savedAt = null;
		error = '';
		try {
			const next = await updatePreferences(prefs);
			prefs = { ...next };
			original = { ...next };
			savedAt = new Date().toLocaleTimeString();
		} catch (e: unknown) {
			error = e instanceof Error ? e.message : "Couldn't save preferences.";
		} finally {
			saving = false;
		}
	}

	const dirty = $derived(
		prefs.notify_email !== original.notify_email ||
			prefs.notify_inapp !== original.notify_inapp,
	);
</script>

<svelte:head>
	<title>Settings — Testimonies.world</title>
	<meta name="description" content="Notification settings — choose whether to receive email and in-app alerts." />
	<meta property="og:description" content="Notification settings — choose whether to receive email and in-app alerts." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Notification settings — choose whether to receive email and in-app alerts." />
</svelte:head>

<div>
	{#if !(data.user?.authenticated ?? $user.authenticated)}
		<LoginRequired title="Notification settings" message="Log in to manage your settings." next="/settings" />
	{:else}
	<header class="page-header">
		<div>
			<h1>Notification settings</h1>
			<p class="page-subtitle">Choose how we tell you about new casework.</p>
		</div>
	</header>

	{#if loading}
		<div class="settings-skeleton" role="status" aria-label="Loading preferences">
			<Skeleton variant="rect" width="100%" height="4rem" />
			<Skeleton variant="rect" width="100%" height="4rem" />
		</div>
	{:else}
		<section class="prefs" aria-label="Notification preferences">
			<label class="pref">
				<input type="checkbox" aria-label="Email notifications" bind:checked={prefs.notify_email} />
				<span>
					Email notifications
					<span class="pref-help">
						Receive an email when a teammate logs or updates casework you should know about. We suppress
						repeat emails within 24 hours, and we never email about deletions.
					</span>
				</span>
			</label>

			<label class="pref">
				<input type="checkbox" aria-label="In-app notifications" bind:checked={prefs.notify_inapp} />
				<span>
					In-app notifications
					<span class="pref-help">
						Show a number on the bell and a list of new casework activity. You can still open the
						notification page even if this is off.
					</span>
				</span>
			</label>

			{#if error}
				<div class="error" role="alert">{error}</div>
			{/if}

			<footer class="form-actions">
				{#if savedAt}
					<span class="saved">Saved at {savedAt}.</span>
				{/if}
				<button
					type="button"
					class="btn btn-primary"
					disabled={!dirty || saving}
					onclick={save}
				>{saving ? 'Saving…' : 'Save changes'}</button>
			</footer>
		</section>
	{/if}
	{/if}
</div>

<style>
	.settings-skeleton {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.prefs {
		max-width: 660px;
	}
	.pref {
		display: flex;
		gap: 0.9rem;
		margin: 0;
		padding: 1.25rem 0;
		border-top: 1px solid var(--color-border-light);
		cursor: pointer;
	}
	.pref-help {
		display: block;
		margin-top: 0.2rem;
		font-weight: 400;
		color: var(--color-text-muted);
	}
	.saved {
		color: var(--color-success);
		font-weight: 700;
	}
</style>
