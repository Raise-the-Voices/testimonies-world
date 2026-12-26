<!--
  QuickActions - a ruled list of shortcuts that jump straight into the right CRUD workflow.

  Each row is a real <a> so it's keyboard-focusable, middle-clickable,
  and gets the same underline-on-hover treatment as any nav link.

  Role gating: each action declares which role gates it. The page that
  embeds this component is responsible for passing the role-aware list;
  this component is intentionally dumb and just renders what it's given.
-->
<script lang="ts">
	import { base } from '$app/paths';

	interface Action {
		label: string;
		description: string;
		href: string;
	}

	interface Props {
		actions: Action[];
	}

	let { actions }: Props = $props();
</script>

<div class="quick-actions ruled-list">
	{#each actions as action (action.href)}
		<a class="quick-action" href="{base}{action.href}">
			<span class="qa-text">
				<span class="qa-label">{action.label}</span>
				<span class="qa-desc">{action.description}</span>
			</span>
		</a>
	{/each}
</div>

<style>
	.quick-action {
		display: block;
		padding: 0.8rem 0;
		text-decoration: none;
		color: var(--color-text);
	}
	.qa-text {
		display: flex;
		flex-direction: column;
	}
	.qa-label {
		color: var(--color-primary);
		font-weight: 700;
		text-decoration: underline;
		text-underline-offset: 0.18em;
	}
	.quick-action:hover .qa-label {
		color: var(--color-primary-deep);
	}
	.qa-desc {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
</style>
