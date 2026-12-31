<!-- A form that is dirty when the test says so. -->
<script lang="ts">
	import { warnBeforeLeaving } from '$lib/unsavedChanges';
	let { isDirty }: { isDirty: () => boolean } = $props();
	warnBeforeLeaving(() => isDirty());
</script>
