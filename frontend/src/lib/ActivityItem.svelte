<!--
  ActivityItem - one row in an activity-feed list.

  Matches the dashboard's "Recent activity" widget geometry:
    [user] [action] [target] ........ [when]

  Used by:
    - /dashboard - the 5-row "Recent activity" widget (no target link,
      no secondary line).
    - /dashboard/audit-logs - the full audit log list, where each
      entry has a clickable target (when the URL pattern is known)
      and a secondary line showing details + IP.

  Lives outside any .dashboard-page scope so both surfaces pick up
  the same styling. The component owns the .activity-item /
  .activity-feed styles so callers don't have to redefine them.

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
		/** Audit target id (numeric). */
		targetId: number;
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
		targetHref = null,
		when,
		secondary = null,
	}: Props = $props();

	const targetName = $derived(targetType.replace(/_/g, ' ').toLowerCase());
</script>

<li class="activity-item">
	<div class="activity-main">
		<span class="activity-meta">
			<span class="activity-user">{user ?? '—'}</span>
			<span class="activity-action">{action}</span>
			{#if targetHref}
				<a href={targetHref} class="activity-target activity-target-link">
					{targetName} <span class="target-id">{targetId}</span>
				</a>
			{:else}
				<span class="activity-target">
					{targetName} <span class="target-id">{targetId}</span>
				</span>
			{/if}
		</span>
		{#if secondary}
			<span class="activity-secondary" title={secondary}>{secondary}</span>
		{/if}
	</div>
	<span class="activity-when">{when}</span>
</li>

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
