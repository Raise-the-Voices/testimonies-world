<script lang="ts">
	import { base } from '$app/paths';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { user, isAdvocate } from '$lib/session';
	import { createContact, getContact, updateContact, ApiError } from '$lib/api';
	import { focusFirstFormError } from '$lib/formFocus';
	import type { Contact, ContactRole } from '$lib/types';
import Skeleton from '$lib/Skeleton.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);
	let saving = $state(false);
	let loading = $state(true);
	let loadError = $state('');
	let formError = $state('');
	let formErrorKind = $state<'generic' | 'network' | 'auth' | 'server' | 'validation'>('generic');
	let errors = $state<Record<string, string>>({});

	// Edit mode: when ?id=X is present, we PATCH instead of POST.
	// Reactive so Back/Forward between ?id=5 and ?id=7 re-hydrates the form.
	let contactId: number | null = $derived.by(() => {
		const raw = $page.url.searchParams.get('id');
		if (!raw) return null;
		const n = Number(raw);
		return Number.isFinite(n) && n > 0 ? n : null;
	});
	const isEdit = $derived(contactId !== null);

	// Form fields. Match the backend Contact model:
	//   name (required), role (required), email, phone, signal, whatsapp, notes
	let name = $state('');
	let role = $state<ContactRole>('other');
	let email = $state('');
	let phone = $state('');
	let signal = $state('');
	let whatsapp = $state('');
	let notes = $state('');

	const roleLabels: Record<string, string> = {
		family: 'Family member',
		advocate: 'Advocate',
		lawyer: 'Lawyer',
		official: 'Government official',
		journalist: 'Journalist',
		reporter: 'Reporter / witness',
		other: 'Other',
	};
	const roleOptions = Object.entries(roleLabels);

	const MAX_FIELD = 1000;

	// Refetch-guard token: Back/Forward between ?id=5 and ?id=7 must not
	// let a slow response for 5 clobber the form populated for 7.
	let loadToken = 0;

	async function load() {
		const token = ++loadToken;
		loadError = '';
		if (contactId === null) {
			// Switching edit → create: clear stale fields.
			name = '';
			role = 'other';
			email = '';
			phone = '';
			signal = '';
			whatsapp = '';
			notes = '';
			loading = false;
			return;
		}
		loading = true;
		try {
			const c = await getContact(contactId);
			if (token !== loadToken) return;
			name = c.name ?? '';
			role = c.role ?? 'other';
			email = c.email ?? '';
			phone = c.phone ?? '';
			signal = c.signal ?? '';
			whatsapp = c.whatsapp ?? '';
			notes = c.notes ?? '';
		} catch (e: unknown) {
			if (token !== loadToken) return;
			if (e instanceof ApiError && e.status === 404) {
				loadError = 'That contact no longer exists.';
			} else if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
				loadError = "You don't have permission to edit this contact.";
			} else {
				loadError =
					e instanceof Error ? e.message : "Couldn't load this contact.";
			}
		} finally {
			if (token === loadToken) loading = false;
		}
	}

	// Re-fetch whenever the route or its ?id= param changes. $effect
	// dedupes unchanged deps, so first-mount + reactive on subsequent nav.
	$effect(() => {
		void contactId;
		void load();
	});

	// DOM order of fields with potential validation errors. focusFirstError
	// walks this list so the user's cursor lands on the topmost problem
	// after they hit Save on a form that's missing a required field.
	const FIELD_ORDER = ['name', 'role', 'email', 'phone', 'signal', 'whatsapp', 'notes'];
	const FIELD_ID_MAP: Record<string, string[]> = {
		// The form's input ids are prefixed with `contact-`.
		name: ['contact-name'],
		role: ['contact-role'],
		email: ['contact-email'],
		phone: ['contact-phone'],
		signal: ['contact-signal'],
		whatsapp: ['contact-whatsapp'],
		notes: ['contact-notes'],
	};

	function validate(): boolean {
		const e: Record<string, string> = {};
		const trimmedName = name.trim();
		if (!trimmedName) {
			e.name = 'Name is required.';
		} else if (trimmedName.length > 255) {
			e.name = 'Name is too long (max 255 characters).';
		}
		if (!role || !roleLabels[role]) {
			e.role = 'Pick a role.';
		}
		if (email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
			e.email = 'Enter a valid email address, or leave it blank.';
		}
		errors = e;
		return Object.keys(e).length === 0;
	}

	async function save() {
		// Re-entrancy guard: a fast double-click can beat the
		// disabled={saving} DOM attribute while a request is in
		// flight. Bail before any state changes.
		if (saving) return;
		if (!validate()) {
			// Pull the user straight to the topmost problem field so
			// it's obvious what needs fixing (vs. a toast that can
			// be missed or auto-dismiss).
			focusFirstFormError(errors, { order: FIELD_ORDER, idMap: FIELD_ID_MAP });
			return;
		}
		formError = '';
		formErrorKind = 'generic';
		saving = true;
		try {
			const payload: Partial<Contact> = {
				name: name.trim(),
				role,
				email: email.trim(),
				phone: phone.trim(),
				signal: signal.trim(),
				whatsapp: whatsapp.trim(),
				notes: notes.trim(),
			};
			if (isEdit && contactId !== null) {
				await updateContact(contactId, payload);
				await goto(`${base}/contacts?saved=1`, { replaceState: true });
			} else {
				await createContact(payload);
				await goto(`${base}/contacts?saved=1`, { replaceState: true });
			}
		} catch (e: unknown) {
			if (e instanceof ApiError) {
				if (e.isValidation && e.fieldErrors && Object.keys(e.fieldErrors).length) {
					// fieldErrors is Record<string, string[]> from Django.
					// Flatten to the first message per field for display.
					const flat: Record<string, string> = {};
					for (const [k, v] of Object.entries(e.fieldErrors)) {
						flat[k] = Array.isArray(v) ? v[0] ?? '' : String(v);
					}
					errors = { ...flat, ...errors };
					formError = 'Please correct the highlighted fields.';
					formErrorKind = 'validation';
				} else if (e.isUnauthorized) {
					formError = 'Your session has expired. Please log in again to continue.';
					formErrorKind = 'auth';
				} else if (e.isServer || e.status === 0) {
					// status === 0 is the network-drop sentinel from api.ts
					formError = e.status === 0
						? e.message  // api.ts already wrote user-friendly copy
						: "The server hit a snag. Please try again in a moment.";
					formErrorKind = e.status === 0 ? 'network' : 'server';
				} else {
					formError = e.message;
					formErrorKind = 'generic';
				}
			} else {
				formError = e instanceof Error ? e.message : 'Something went wrong.';
			}
		} finally {
			// Reset regardless of success/failure so any unhandled
			// path (e.g. a navigation race during goto) doesn't
			// leave the button stuck disabled.
			saving = false;
		}
	}

	function cancel() {
		goto(`${base}/contacts`);
	}
</script>

<svelte:head>
	<title>{isEdit ? 'Edit contact' : 'New contact'} — Testimonies.world</title>
	<meta name="description" content="Add or edit a contact — advocate, lawyer, family member, official — to the private contacts registry." />
	<meta property="og:description" content="Add or edit a contact — advocate, lawyer, family member, official — to the private contacts registry." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Add or edit a contact — advocate, lawyer, family member, official — to the private contacts registry." />
</svelte:head>

<div class="form-narrow">
	{#if !isAdvocate(currentUser)}
		<LoginRequired
			title="Contacts"
			message="You must be logged in as an advocate to manage contacts."
			next="/contacts"
		/>
	{:else if loading}
		<div class="contact-skeleton" role="status" aria-label="Loading contact">
			<Skeleton variant="text-block" lines={5} />
		</div>
	{:else if loadError}
		<section class="state-card" role="alert">
			<h1 class="state-title">Could not load this contact</h1>
			<p class="state-body">{loadError}</p>
			<div class="state-actions">
				<a class="btn btn-secondary" href="{base}/contacts">Back to contacts</a>
			</div>
		</section>
	{:else}
		<header class="form-header">
			<a class="back-link" href="{base}/contacts">Back to contacts</a>
			<h1>{isEdit ? 'Edit contact' : 'New contact'}</h1>
			<p class="form-intro">
				{#if isEdit}
					Update this contact's details. Edits are logged.
				{:else}
					People involved in cases: family, lawyers, journalists and officials. Always private, only
					advocates see them.
				{/if}
			</p>
		</header>

		<form onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
			{#if formError}
				<div class="form-error form-error-{formErrorKind}" role="alert">
					<span>{formError}</span>
					{#if formErrorKind === 'auth'}
						<div class="form-error-actions">
							<button type="button" class="btn btn-secondary" onclick={() => location.reload()}>
								Refresh session
							</button>
							<a class="btn" href="{base}/accounts/google/login/?next={base}/contacts/new">
								Log in again
							</a>
						</div>
					{/if}
				</div>
			{/if}

			<section class="form-section" aria-labelledby="sec-who">
				<h2 id="sec-who" class="form-section-title">Who they are</h2>
				<div class="form-grid">
				<!-- Name — full width, primary field -->
				<div class="field">
					<label for="contact-name">Name</label>
					<input
						id="contact-name"
						type="text"
						class="input--search"
						class:has-error={!!errors.name}
						bind:value={name}
						autocomplete="off"
						required
						maxlength={255}
						placeholder="e.g. Layla Hassan"
					/>
					{#if errors.name}
						<p class="field-error">{errors.name}</p>
					{/if}
				</div>

				<!-- Role -->
				<div class="field">
					<label for="contact-role">Role</label>
					<select
						id="contact-role"
						class="select--filter"
						class:has-error={!!errors.role}
						bind:value={role}
					>
						{#each roleOptions as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
					</select>
					{#if errors.role}
						<p class="field-error">{errors.role}</p>
					{/if}
				</div>

			</div>
			</section>
			<section class="form-section" aria-labelledby="sec-reach">
				<h2 id="sec-reach" class="form-section-title">How to reach them</h2>
				<p class="form-section-desc">Fill in whatever you have.</p>
				<div class="form-grid">
				<!-- Email -->
				<div class="field">
					<label for="contact-email">Email</label>
					<input
						id="contact-email"
						type="email"
						class="input--search"
						class:has-error={!!errors.email}
						bind:value={email}
						autocomplete="off"
						maxlength={255}
						placeholder="name@example.org"
					/>
					{#if errors.email}
						<p class="field-error">{errors.email}</p>
					{/if}
				</div>

				<!-- Phone -->
				<div class="field">
					<label for="contact-phone">Phone</label>
					<input
						id="contact-phone"
						type="tel"
						class="input--search"
						bind:value={phone}
						autocomplete="off"
						maxlength={50}
						placeholder="+1 555 0100"
					/>
				</div>

				<!-- Signal -->
				<div class="field">
					<label for="contact-signal">Signal handle</label>
					<input
						id="contact-signal"
						type="text"
						class="input--search"
						bind:value={signal}
						autocomplete="off"
						maxlength={50}
						placeholder="@username"
					/>
				</div>

				<!-- WhatsApp -->
				<div class="field">
					<label for="contact-whatsapp">WhatsApp</label>
					<input
						id="contact-whatsapp"
						type="text"
						class="input--search"
						bind:value={whatsapp}
						autocomplete="off"
						maxlength={50}
						placeholder="+1 555 0100"
					/>
				</div>

			</div>
			</section>
			<section class="form-section" aria-labelledby="sec-notes">
				<h2 id="sec-notes" class="form-section-title">Notes</h2>
				<div class="form-grid">
				<!-- Notes — full width, textarea -->
				<div class="field field-full">
					<label for="contact-notes">Background</label>
					<textarea
						id="contact-notes"
						class="input--search"
						bind:value={notes}
						maxlength={MAX_FIELD}
						placeholder="Background, context, how you connected — anything that helps the team."
					></textarea>
					<div class="field-counter" aria-live="polite">
						{notes.length} / {MAX_FIELD}
					</div>
				</div>
			</div>

			</section>

			<div class="form-actions">
				<button
					type="submit"
					class="btn btn-primary"
					disabled={saving}
				>{saving ? 'Saving…' : isEdit ? 'Save changes' : 'Create contact'}</button>
				<button
					type="button"
					class="btn btn-secondary"
					onclick={cancel}
					disabled={saving}
				>Cancel</button>
			</div>
		</form>
	{/if}
</div>
