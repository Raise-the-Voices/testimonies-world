<!-- SignOutForm: a real form, so signing out needs a click and not just a link. -->
<script lang="ts">
	import { base } from '$app/paths';
	import { prepareSignOut } from './signOut';
</script>

<form method="POST" action="{base}/accounts/logout/" onsubmit={prepareSignOut}>
	<input type="hidden" name="csrfmiddlewaretoken" value="" />
	<button type="submit">Sign out</button>
</form>

<style>
	form {
		margin: 0;
	}
	button {
		width: 100%;
		min-height: 44px;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		font-weight: 700;
		text-align: start;
		cursor: pointer;
	}
	button:hover {
		text-decoration: underline;
		text-underline-offset: 6px;
	}
</style>
