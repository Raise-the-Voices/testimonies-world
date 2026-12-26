<!--
  LoginRequired: what a team page shows to someone without access. One
  sentence and a way to log in, the same on every page.
-->
<script lang="ts">
	import { base } from '$app/paths';

	interface Props {
		message: string;
		/** Path to return to after logging in, e.g. "/casework". */
		next: string;
	}
	let { message, next }: Props = $props();
</script>

<p class="muted">
	{message}
	<a href="{base}/accounts/google/login/?next={base}{next}">Login</a>
</p>
