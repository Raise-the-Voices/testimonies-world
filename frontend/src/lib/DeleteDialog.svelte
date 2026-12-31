<!-- "Are you sure?" for one row: asks, deletes, and shows a refusal in place. -->
<script lang="ts">
	import ConfirmModal from '$lib/ConfirmModal.svelte';
	import { describeFailure } from '$lib/formError';
	import { showToast } from '$lib/toast';

	interface Props {
		/** "contact", "casework record"… */
		what: string;
		/** What is about to be deleted; null while nothing is. */
		target: { text: string; remove: () => Promise<unknown> } | null;
		onClose: () => void;
	}
	let { what, target, onClose }: Props = $props();

	let stage = $state<'confirming' | 'pending' | 'error'>('confirming');
	let message = $state('');

	async function run() {
		if (!target || stage === 'pending') return;
		stage = 'pending';
		try {
			await target.remove();
			showToast(`The ${what} is deleted.`, { variant: 'success' });
			close();
		} catch (e) {
			message = (await describeFailure(e, 'delete')).message;
			stage = 'error';
		}
	}
	function close() {
		stage = 'confirming';
		onClose();
	}
</script>

{#if target}
	<ConfirmModal
		open
		{stage}
		title={stage === 'error' ? `The ${what} was not deleted` : `Delete this ${what}?`}
		body={target.text}
		errorMessage={message}
		onConfirm={run}
		onCancel={close}
	/>
{/if}
