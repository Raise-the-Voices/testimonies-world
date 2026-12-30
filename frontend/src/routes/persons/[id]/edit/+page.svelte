<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getPerson, updatePerson } from '$lib/api';
	import { CATEGORIES_FAILED, loadCategories } from '$lib/categories';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import {
		changedPersonFields,
		emptyPerson,
		hasPrivateFields,
		PERSON_FIELD_KEYS,
		personFromApi,
		personProblems,
		type Portrait,
	} from '$lib/personForm';
	import PersonFields from '$lib/PersonFields.svelte';
	import { isAdvocate, isVolunteer, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import type { PersonCategory } from '$lib/types';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let allowed = $derived(isVolunteer(currentUser));
	let personId = $derived(page.params.id!);

	let person = $state(emptyPerson());
	let loaded = $state(emptyPerson());
	let portrait = $state<Portrait>({ file: null, removed: false });
	let storedPortrait = $state<string | null>(null);

	let categories = $state<PersonCategory[]>([]);
	let categoriesError = $state('');

	/** The form is shown only when the whole case was read. */
	let stage = $state<'loading' | 'failed' | 'ready'>('loading');
	let loadError = $state<{ message: string; signedOut: boolean }>({ message: '', signedOut: false });
	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let formEl: HTMLFormElement | null = $state(null);

	let changes = $derived(changedPersonFields(person, loaded));
	let dirty = $derived(
		stage === 'ready' && (Object.keys(changes).length > 0 || !!portrait.file || portrait.removed),
	);
	warnBeforeLeaving(() => dirty);

	let token = 0;
	async function load(id: string) {
		const mine = ++token;
		stage = 'loading';
		failure = null;
		try {
			const answer = await getPerson(id);
			if (mine !== token) return;
			if (!hasPrivateFields(answer)) {
				loadError = {
					message: 'You have been signed out, so the private part of this case could not be read.',
					signedOut: true,
				};
				stage = 'failed';
				return;
			}
			person = personFromApi(answer);
			loaded = personFromApi(answer);
			portrait = { file: null, removed: false };
			storedPortrait = answer.profile_image_url ?? null;
			stage = 'ready';
		} catch (e) {
			const described = await describeFailure(e, 'load');
			if (mine !== token) return;
			loadError = { message: described.message, signedOut: described.kind === 'session' };
			stage = 'failed';
		}
	}

	$effect(() => {
		if (allowed) void load(personId);
	});
	$effect(() => {
		if (!allowed) return;
		loadCategories()
			.then((rows) => (categories = rows))
			.catch(() => (categoriesError = CATEGORIES_FAILED));
	});

	async function save() {
		if (saving) return;
		const problems = personProblems(person, Object.keys(changes));
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		failure = null;
		saving = true;
		try {
			// The photo goes in its own request: a form upload cannot say "empty".
			const values = portrait.removed ? { ...changes, profile_image: null } : changes;
			if (Object.keys(values).length > 0) {
				const sent = $state.snapshot(person);
				await updatePerson(personId, values);
				loaded = sent;
			}
			if (portrait.file) {
				const body = new FormData();
				body.append('profile_image', portrait.file);
				await updatePerson(personId, body);
			}
			portrait = { file: null, removed: false };
			await goto(`${base}/persons/${personId}`, { replaceState: true });
		} catch (e) {
			failure = await describeFailure(e);
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head>
	<title>Edit case — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div>
	{#if !allowed}
		<LoginRequired message="You must be logged in as a volunteer to edit cases." next="/persons/{personId}/edit" />
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/persons/{personId}">← Back to the case</a>
			<h1>Edit case{#if stage === 'ready' && loaded.name}: <bdi>{loaded.name}</bdi>{/if}</h1>
		</header>

		{#if stage === 'loading'}
			<div class="form-narrow" role="status" aria-label="Loading the case">
				<Skeleton variant="card" />
				<Skeleton variant="card" />
			</div>
		{:else if stage === 'failed'}
			<ErrorCard
				title="The case could not be opened for editing"
				message={loadError.message}
				retry={() => load(personId)}
				back={loadError.signedOut
					? { href: `${base}/accounts/google/login/?next=${encodeURIComponent(page.url.pathname)}`, label: 'Log in' }
					: undefined}
				headingLevel={2}
			/>
		{:else}
			<div class="form-narrow">
				<form bind:this={formEl} onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
					<PersonFields
						bind:form={person}
						bind:portrait
						{storedPortrait}
						errors={failure?.fieldErrors ?? {}}
						{categories}
						{categoriesError}
						canPublish={isAdvocate(currentUser)}
					/>
					<FormErrorBanner {failure} shownFields={PERSON_FIELD_KEYS} />
					<div class="form-actions">
						<button type="submit" class="btn" disabled={saving}>
							{#if saving}<span class="spinner" aria-hidden="true"></span> Saving…{:else}Save changes{/if}
						</button>
						<a class="btn btn-secondary" href="{base}/persons/{personId}">Cancel</a>
					</div>
				</form>
			</div>
		{/if}
	{/if}
</div>
