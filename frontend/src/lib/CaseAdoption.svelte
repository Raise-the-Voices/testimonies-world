<!--
	"I am responsible for following this case."

	States:
	  - nobody holds it      -> "Adopt this case"
	  - I hold it            -> "Still on it" (renews) and "Let go" (releases)
	  - someone else holds it -> their name, no button

	The holder's name is text interpolated by Svelte (escaped), never HTML.
	Mount it for volunteers only; the endpoint refuses everyone else.
-->
<script lang="ts">
	import { onMount } from 'svelte';
	import { adoptCase, getCaseAdoption, releaseCase, type CaseAdoptionState } from '$lib/api';
	import { ApiError } from '$lib/api/errors';
	import { formatFullDate } from '$lib/dateFormat';

	interface Props {
		personId: number | string;
	}

	let { personId }: Props = $props();

	let adoption = $state<CaseAdoptionState | null>(null);
	let busy = $state(false);
	let error = $state('');

	onMount(async () => {
		try {
			adoption = await getCaseAdoption(personId);
		} catch {
			// The button is an extra on the page; if the adoption cannot be
			// read, show nothing rather than a control that may be wrong.
		}
	});

	async function adopt() {
		busy = true;
		error = '';
		try {
			adoption = await adoptCase(personId);
		} catch (e) {
			if (e instanceof ApiError && e.status === 409) {
				// Someone adopted it first: show them instead.
				adoption = e.body as CaseAdoptionState;
				error = 'Someone else is already following this case.';
			} else {
				error = e instanceof Error ? e.message : 'Could not update this case.';
			}
		} finally {
			busy = false;
		}
	}

	async function letGo() {
		busy = true;
		error = '';
		try {
			await releaseCase(personId);
			adoption = { adopted_by_me: false, adopter_name: null, adoption_expires_on: null };
		} catch (e) {
			error = e instanceof Error ? e.message : 'Could not let go of this case.';
		} finally {
			busy = false;
		}
	}
</script>

{#if adoption}
	<div class="case-adoption">
		{#if adoption.adopted_by_me}
			<button type="button" class="btn btn-primary" onclick={adopt} disabled={busy}>
				Still on it
			</button>
			<button type="button" class="btn btn-secondary" onclick={letGo} disabled={busy}>
				Let go
			</button>
			{#if adoption.adoption_expires_on}
				<span class="small muted">Yours until {formatFullDate(adoption.adoption_expires_on)}</span>
			{/if}
		{:else if adoption.adopter_name}
			<span class="small muted">{adoption.adopter_name} is following this case</span>
		{:else}
			<button type="button" class="btn btn-primary" onclick={adopt} disabled={busy}>
				Adopt this case
			</button>
		{/if}
		{#if error}
			<span class="small case-adoption-error" role="alert">{error}</span>
		{/if}
	</div>
{/if}

<style>
	.case-adoption {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
	}
	.case-adoption-error {
		color: var(--color-error, #b71212);
	}
</style>
