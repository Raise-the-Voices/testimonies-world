<script lang="ts">
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { describeFailure, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { getPreferences, updatePreferences, type UserPreferences } from '$lib/notification';
	import { user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import { showToast } from '$lib/toast';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let signedIn = $derived((data.user ?? $user).authenticated);
	let saved = $state<UserPreferences | null>(null);
	let prefs = $state<UserPreferences>({ notify_email: false, notify_inapp: false });
	let loadError = $state('');
	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);

	let dirty = $derived(
		!!saved && (prefs.notify_email !== saved.notify_email || prefs.notify_inapp !== saved.notify_inapp),
	);

	function show(answer: UserPreferences) {
		saved = answer;
		prefs = { ...answer };
	}

	async function load() {
		loadError = '';
		try {
			show(await getPreferences());
		} catch (e) {
			loadError = (await describeFailure(e, 'load')).message;
		}
	}
	$effect(() => {
		if (signedIn) void load();
	});

	async function save() {
		saving = true;
		failure = null;
		try {
			show(await updatePreferences(prefs));
			showToast('Your settings are saved.', { variant: 'success' });
		} catch (e) {
			failure = await describeFailure(e);
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head>
	<title>Settings — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !signedIn}
	<LoginRequired message="Log in to change your settings." next="/settings" />
{:else}
	<header class="page-header">
		<h1>Notification settings</h1>
	</header>

	{#if loadError}
		<ErrorCard title="Your settings could not be loaded" message={loadError} retry={load} headingLevel={2} />
	{:else if !saved}
		<div role="status" aria-label="Loading your settings"><Skeleton variant="card" /></div>
	{:else}
		<form
			class="prefs"
			onsubmit={(e) => {
				e.preventDefault();
				save();
			}}
		>
			<label class="pref">
				<input type="checkbox" bind:checked={prefs.notify_email} aria-describedby="help-email" />
				<span>
					Email
					<span class="pref-help" id="help-email">
						When a colleague adds or updates casework that concerns you, at most one email a day about the same
						record.
					</span>
				</span>
			</label>
			<label class="pref">
				<input type="checkbox" bind:checked={prefs.notify_inapp} aria-describedby="help-inapp" />
				<span>
					On this site
					<span class="pref-help" id="help-inapp">
						A number on the bell and an entry in your notifications. Nothing new is listed while this is off.
					</span>
				</span>
			</label>

			<FormErrorBanner {failure} />
			<div class="form-actions">
				<button type="submit" class="btn" disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save changes'}</button>
			</div>
		</form>
	{/if}
{/if}

<style>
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
</style>
