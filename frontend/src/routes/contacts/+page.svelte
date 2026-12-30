<!-- The people around the cases. Never public. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import { deleteContact } from '$lib/api';
	import DeleteDialog from '$lib/DeleteDialog.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import Icon from '$lib/Icon.svelte';
	import { contactRoleLabels } from '$lib/labels';
	import LoginRequired from '$lib/LoginRequired.svelte';
	import { isAdvocate, user } from '$lib/session';
	import type { Contact } from '$lib/types';
	import { setFilters } from '$lib/urlFilters';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let currentUser = $derived(data.user ?? $user);
	let role = $derived(page.url.searchParams.get('role') ?? '');

	let deleting = $state<Contact | null>(null);
	let target = $derived.by(() => {
		const contact = deleting;
		if (!contact) return null;
		return {
			text: `${contact.name} will no longer be listed. The entry is kept for the audit log.`,
			remove: async () => {
				await deleteContact(contact.id);
				await invalidateAll();
			},
		};
	});
</script>

<svelte:head>
	<title>Contacts — Testimonies.world</title>
	<meta name="robots" content="noindex" />
</svelte:head>

{#if !isAdvocate(currentUser)}
	<LoginRequired message="You must be logged in as an advocate to view contacts." next="/contacts" />
{:else}
	<header class="page-header">
		<div>
			<h1>Contacts</h1>
			<p class="page-subtitle">
				Families, lawyers, journalists and officials around the cases. Only advocates and admins see this.
			</p>
		</div>
		<a class="btn" href="{base}/contacts/new">Add a contact</a>
	</header>

	<div class="contacts-toolbar">
		<div class="field">
			<label for="role-filter">Role</label>
			<select id="role-filter" value={role} onchange={(e) => setFilters({ role: e.currentTarget.value })}>
				<option value="">All roles</option>
				{#each Object.entries(contactRoleLabels) as [value, label] (value)}<option {value}>{label}</option>{/each}
			</select>
		</div>
		{#if data.contacts.length > 0}
			<span role="status">{data.contacts.length} {data.contacts.length === 1 ? 'contact' : 'contacts'}</span>
		{/if}
	</div>

	{#if data.error}
		<ErrorCard title="The contacts could not be loaded" message={data.error} retry={invalidateAll} headingLevel={2} />
	{:else if data.contacts.length === 0}
		<div class="state-card state-empty">
			<h2 class="state-title">{role ? 'No contact has this role' : 'No contacts yet'}</h2>
			{#if role}
				<button type="button" class="link-btn" onclick={() => setFilters({ role: '' })}>Show all roles</button>
			{/if}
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
						<th scope="col">WhatsApp</th>
						<th scope="col" class="th-actions" aria-label="Actions"></th>
					</tr>
				</thead>
				<tbody>
					{#each data.contacts as contact (contact.id)}
						<tr>
							<td data-label="Name" class="cell-name"><bdi>{contact.name}</bdi></td>
							<td data-label="Role" class="cell-key">
								{contactRoleLabels[contact.role] ?? contact.role}
							</td>
							<td data-label="Email" class:is-empty={!contact.email}><bdi>{contact.email || '—'}</bdi></td>
							<td data-label="Phone" class:is-empty={!contact.phone}><bdi>{contact.phone || '—'}</bdi></td>
							<td data-label="Signal" class="cell-labelled" class:is-empty={!contact.signal}><bdi>{contact.signal || '—'}</bdi></td>
							<td data-label="WhatsApp" class="cell-labelled" class:is-empty={!contact.whatsapp}><bdi>{contact.whatsapp || '—'}</bdi></td>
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
									onclick={() => (deleting = contact)}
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

	<DeleteDialog what="contact" {target} onClose={() => (deleting = null)} />
{/if}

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
