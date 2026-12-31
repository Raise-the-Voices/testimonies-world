<!--
  ActivityItem: one row of an activity list, "who did what to which record",
  with the time opposite. Used by the dashboard and the audit log.
-->
<script lang="ts">
	interface Props {
		/** Username (or user-id when the API only exposes the FK).
		 *  Accepts string OR number so both surfaces — the dashboard
		 *  (where /api/dashboard/ joins users) and the audit log
		 *  (where /api/audit-logs/ returns the raw FK) — can use the
		 *  same component without coercion. */
		user: string | number | null;
		/** Action key — shown as a word. */
		action: string;
		/** Audit target type, e.g. "person", "report", "media". */
		targetType: string;
		/** Audit target id; 0 stands for a whole list. */
		targetId: number;
		/** Name of the person the record is about, when the server sends it. */
		targetLabel?: string | null;
		/** When set, the target renders as a link to this URL.
		 *  When null/undefined, target is a plain span. */
		targetHref?: string | null;
		/** Pre-formatted "when" string (e.g. "5m ago"). The caller
		 *  owns formatting so the component stays render-only. */
		when: string;
		/** Optional secondary line below the primary meta — used by
		 *  the audit log to surface details + IP. */
		secondary?: string | null;
	}

	let {
		user,
		action,
		targetType,
		targetId,
		targetLabel = null,
		targetHref = null,
		when,
		secondary = null,
	}: Props = $props();

	const WORDS: Record<string, string> = {
		person: 'case',
		casework: 'casework record',
		caseworkrecord: 'casework record',
		familyrelationship: 'family link',
		auditlog: 'audit log entry',
	};
	const target = $derived(WORDS[targetType.toLowerCase()] ?? targetType.replace(/_/g, ' '));
</script>

<li class="activity-item">
	<div class="activity-main">
		<span class="activity-meta">
			<span class="activity-user">{user ?? '—'}</span>
			<span class="activity-action">{action}</span>
			{#if targetHref}
				<a href={targetHref} class="activity-target activity-target-link">{@render record()}</a>
			{:else}
				<span class="activity-target">{@render record()}</span>
			{/if}
		</span>
		{#if secondary}
			<span class="activity-secondary" title={secondary}>{secondary}</span>
		{/if}
	</div>
	<span class="activity-when">{when}</span>
</li>

{#snippet record()}
	{#if targetId === 0}{target} list{:else}{target} {#if targetLabel}<bdi>{targetLabel}</bdi>{:else}{targetId}{/if}{/if}
{/snippet}

<style>
	.activity-item {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.25rem 1rem;
		padding: 0.8rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.activity-main {
		flex: 1 1 auto;
		min-width: 0;
		display: flex;
		flex-direction: column;
	}
	.activity-user {
		font-weight: 700;
	}
	.activity-secondary,
	.activity-when {
		font-size: 0.94rem;
		color: var(--color-text-muted);
		overflow-wrap: anywhere;
	}
	.activity-when {
		flex: none;
	}
</style>
