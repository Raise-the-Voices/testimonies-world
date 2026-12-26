<!--
  FormOutline: the column beside a long form. Links to its sections, plus
  anything the page adds underneath. The links are hidden on small screens,
  where the form starts right away.
-->
<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		/** [section heading id, label] in page order. */
		sections: [string, string][];
		children?: Snippet;
	}
	let { sections, children }: Props = $props();
</script>

<aside class="form-aside">
	<nav aria-labelledby="form-outline-title">
		<h2 id="form-outline-title">On this page</h2>
		<ul class="ruled-list">
			{#each sections as [id, label] (id)}
				<li><a href="#{id}">{label}</a></li>
			{/each}
		</ul>
	</nav>
	{@render children?.()}
</aside>

<style>
	.form-aside {
		display: flex;
		flex-direction: column;
		gap: 1.75rem;
	}
	h2 {
		margin: 0 0 0.6rem;
		font-size: 1.25rem;
	}
	li {
		padding: 0;
	}
	a {
		display: flex;
		align-items: center;
		min-height: 44px;
	}
	@media (max-width: 980px) {
		nav {
			display: none;
		}
	}
</style>
