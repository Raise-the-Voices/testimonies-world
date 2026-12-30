<!-- Add a contact, or edit one with `?id=`. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { createContact, getContact, getContacts, updateContact } from '$lib/api';
	import { createOnce } from '$lib/createOnce';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import FormField from '$lib/FormField.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import Icon from '$lib/Icon.svelte';
	import { contactRoleLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { isAdvocate, user } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import { showToast } from '$lib/toast';
	import type { Contact, ContactRole } from '$lib/types';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let allowed = $derived(isAdvocate(data.user ?? $user));
	let contactId = $derived(Number(page.url.searchParams.get('id')) || null);
	let title = $derived(contactId === null ? 'New contact' : 'Edit contact');

	const FIELDS = ['name', 'role', 'email', 'phone', 'signal', 'whatsapp', 'notes'] as const;
	const MAX_NOTES = 5000;
	const empty = () => ({
		name: '',
		role: 'other' as ContactRole,
		email: '',
		phone: '',
		signal: '',
		whatsapp: '',
		notes: '',
	});
	let form = $state(empty());
	let loaded = $state(JSON.stringify(empty()));

	let stage = $state<'loading' | 'failed' | 'ready'>('loading');
	let loadError = $state('');
	let saving = $state(false);
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	warnBeforeLeaving(() => stage === 'ready' && JSON.stringify(form) !== loaded);

	// Back and Forward between two contacts must not show the slower answer.
	let token = 0;
	async function load(id: number | null) {
		const mine = ++token;
		failure = null;
		const values = empty();
		if (id !== null) {
			stage = 'loading';
			try {
				const contact = await getContact(id);
				for (const key of FIELDS) if (contact[key]) Object.assign(values, { [key]: contact[key] });
			} catch (e) {
				const { message } = await describeFailure(e, 'load');
				if (mine !== token) return;
				loadError = message;
				stage = 'failed';
				return;
			}
			if (mine !== token) return;
		}
		form = values;
		loaded = JSON.stringify(values);
		stage = 'ready';
	}
	$effect(() => {
		if (allowed) void load(contactId);
	});

	const once = createOnce<Partial<Contact>, Contact>(
		createContact,
		async (body) => {
			const answer = await getContacts({ search: body.name ?? '' });
			const rows = Array.isArray(answer) ? answer : answer.results;
			return rows.find((row) => FIELDS.every((key) => (row[key] ?? '') === body[key]));
		},
		(row, body) => updateContact(row.id, body),
	);

	async function save() {
		if (saving) return;
		const problems: Record<string, string> = {};
		if (!form.name.trim()) problems.name = 'Enter a name.';
		if (form.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))
			problems.email = 'Enter a full email address, or leave it empty.';
		if (form.notes.length > MAX_NOTES) problems.notes = `Shorten this to ${MAX_NOTES.toLocaleString('en')} characters.`;
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		saving = true;
		failure = null;
		try {
			const body: Partial<Contact> = { role: form.role };
			for (const key of FIELDS) if (key !== 'role') body[key] = form[key].trim();
			if (contactId === null) await once.create(body);
			else await updateContact(contactId, body);
			loaded = JSON.stringify(form);
			showToast('The contact is saved.', { variant: 'success' });
			await goto(`${base}/contacts`, { replaceState: true });
		} catch (e) {
			failure = await describeFailure(e);
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head>
	<title>{title} — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

<div class="form-narrow">
	{#if !allowed}
		<LoginRequired message="You must be logged in as an advocate to work on contacts." next="/contacts" />
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/contacts">← Back to contacts</a>
			<h1>{title}</h1>
		</header>

		{#if stage === 'loading'}
			<div role="status" aria-label="Loading the contact"><Skeleton variant="card" /></div>
		{:else if stage === 'failed'}
			<ErrorCard title="The contact could not be opened" message={loadError} retry={() => load(contactId)} headingLevel={2} />
		{:else}
			<form bind:this={formEl} onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
				<p class="form-intro">
					<span class="private-mark"><Icon name="lock" size={15} /></span>
					Only advocates and admins can read contacts.
				</p>
				<div class="form-grid">
					<FormField id="contact-name" label="Name" required error={errors.name}>
						{#snippet children(a)}<input {...a} bind:value={form.name} maxlength="255" autocomplete="off" dir="auto" />{/snippet}
					</FormField>
					<FormField id="contact-role" label="Role" error={errors.role}>
						{#snippet children(a)}
							<select {...a} bind:value={form.role}>
								{#each Object.entries(contactRoleLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
							</select>
						{/snippet}
					</FormField>
					<FormField id="contact-email" label="Email" error={errors.email}>
						{#snippet children(a)}<input {...a} type="email" bind:value={form.email} maxlength="254" autocomplete="off" />{/snippet}
					</FormField>
					<FormField id="contact-phone" label="Phone" error={errors.phone}>
						{#snippet children(a)}<input {...a} type="tel" bind:value={form.phone} maxlength="50" autocomplete="off" dir="ltr" />{/snippet}
					</FormField>
					<FormField id="contact-signal" label="Signal" error={errors.signal} help="A number or a user name.">
						{#snippet children(a)}<input {...a} bind:value={form.signal} maxlength="50" autocomplete="off" dir="ltr" />{/snippet}
					</FormField>
					<FormField id="contact-whatsapp" label="WhatsApp" error={errors.whatsapp}>
						{#snippet children(a)}<input {...a} type="tel" bind:value={form.whatsapp} maxlength="50" autocomplete="off" dir="ltr" />{/snippet}
					</FormField>
					<FormField
						id="contact-notes"
						label="Notes"
						full
						error={errors.notes}
						help="How this person is connected to the cases."
						count={{ used: form.notes.length, max: MAX_NOTES }}
					>
						{#snippet children(a)}<textarea {...a} rows="4" bind:value={form.notes} dir="auto"></textarea>{/snippet}
					</FormField>
				</div>

				<FormErrorBanner {failure} shownFields={[...FIELDS]} />
				<div class="form-actions">
					<button type="submit" class="btn" disabled={saving}>{saving ? 'Saving…' : contactId === null ? 'Add contact' : 'Save changes'}</button>
					<a class="btn btn-secondary" href="{base}/contacts">Cancel</a>
				</div>
			</form>
		{/if}
	{/if}
</div>
