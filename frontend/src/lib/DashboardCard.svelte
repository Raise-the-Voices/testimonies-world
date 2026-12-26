<!--
  DashboardCard - chrome wrapper for each dashboard section.

  Reused by:
    - Stat tiles (one card per tile)
    - QuickActions card
    - RecentActivity card
    - StatusBreakdown card
    - any future section

  An error or empty section reads as one from its words, not from a colour.
-->
<script lang="ts">
	interface Props {
		title?: string;
		subtitle?: string;
		/** What the section holds. */
		variant?: 'default' | 'error' | 'empty';
		/** Optional trailing slot rendered in the header right side
		 *  (typically a Refresh button or a "View all ->" link). */
		trailing?: import('svelte').Snippet;
		children: import('svelte').Snippet;
	}

	let {
		title,
		subtitle,
		variant = 'default',
		trailing,
		children,
	}: Props = $props();
</script>

<section class="dashboard-card card-{variant}">
	{#if title || trailing}
		<header class="card-header">
			<div class="card-titles">
				{#if title}
					<h2 class="card-title">{title}</h2>
				{/if}
				{#if subtitle}
					<p class="card-subtitle">{subtitle}</p>
				{/if}
			</div>
			{#if trailing}
				<div class="card-trailing">
					{@render trailing()}
				</div>
			{/if}
		</header>
	{/if}
	<div class="card-body">
		{@render children()}
	</div>
</section>

<style>
	.card-header {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 0 1rem;
		margin-bottom: 0.9rem;
	}
	.card-titles {
		min-width: 0;
	}
	.card-title {
		margin: 0;
		font-size: 1.5rem;
	}
	.card-subtitle {
		margin: 0.2rem 0 0;
		color: var(--color-text-muted);
	}
	.card-error {
		padding: 1.25rem 1.5rem;
		border: 1px solid var(--color-danger-border);
		border-radius: var(--radius-card);
		background: var(--color-danger-bg);
	}
</style>
