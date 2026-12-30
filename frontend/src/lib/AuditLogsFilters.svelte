<!--
  AuditLogsFilters — filter bar for /dashboard/audit-logs.

  The parent owns the URL search-params state and passes the current
  values via bind:. The component emits an `oncommit` callback on blur
  / change events (not on every keystroke) so the parent can call
  goto() with merged params — this keeps the URL the source of truth
  and avoids hammering the server while typing.
-->
<script lang="ts">
	interface Props {
		username: string;
		action: string;
		targetType: string;
		timestampAfter: string;
		timestampBefore: string;
		search: string;
		oncommit: () => void;
		onclear: () => void;
	}

	let {
		username = $bindable(''),
		action = $bindable(''),
		targetType = $bindable(''),
		timestampAfter = $bindable(''),
		timestampBefore = $bindable(''),
		search = $bindable(''),
		oncommit,
		onclear,
	}: Props = $props();

	// Action + target_type enums. Must match backend AuditLog.Action
	// and the strings used by _audit() helpers in viewsets — adding
	// a new action on the backend means adding it here too.
	const ACTIONS = ['viewed', 'edited', 'deleted', 'downloaded'] as const;
	// Common target_type values. We don't enumerate exhaustively because
	// the underlying audit_log.target_type is a free-form CharField;
	// any new model that emits audit rows will appear here as a new
	// option, surfaced via the dropdown (the backend filters on
	// exact match, so unknown values still work via the search field).
	const TARGET_TYPES = [
		'person',
		'report',
		'media',
		'casework',
		'contact',
		'relationship',
		'category',
	] as const;
</script>

<div class="filters" aria-label="Audit log filters">
	<div class="filter-bar">
		<label class="field">
			<span class="form-label">User</span>
			<input
				type="text"
				placeholder="username"
				bind:value={username}
				onblur={oncommit}
				onkeydown={(e) => e.key === 'Enter' && oncommit()}
				autocomplete="off"
			/>
		</label>
		<label class="field">
			<span class="form-label">Action</span>
			<select bind:value={action} onchange={oncommit}>
				<option value="">Any</option>
				{#each ACTIONS as a (a)}
					<option value={a}>{a.charAt(0).toUpperCase() + a.slice(1)}</option>
				{/each}
			</select>
		</label>
		<label class="field">
			<span class="form-label">Record</span>
			<select bind:value={targetType} onchange={oncommit}>
				<option value="">Any</option>
				{#each TARGET_TYPES as t (t)}
					<option value={t}>{t === 'person' ? 'Case' : t.charAt(0).toUpperCase() + t.slice(1)}</option>
				{/each}
			</select>
		</label>
		<label class="field">
			<span class="form-label">Search</span>
			<input
				type="text"
				placeholder="details, IP, username…"
				bind:value={search}
				onblur={oncommit}
				onkeydown={(e) => e.key === 'Enter' && oncommit()}
				autocomplete="off"
			/>
		</label>
		<label class="field">
			<span class="form-label">From</span>
			<input
				type="datetime-local"
				bind:value={timestampAfter}
				onchange={oncommit}
			/>
		</label>
		<label class="field">
			<span class="form-label">To</span>
			<input
				type="datetime-local"
				bind:value={timestampBefore}
				onchange={oncommit}
			/>
		</label>
	</div>
	{#if username || action || targetType || search || timestampAfter || timestampBefore}
		<div class="filter-actions">
			<button type="button" class="btn btn-secondary" onclick={onclear}>
				Clear filters
			</button>
		</div>
	{/if}
</div>

<style>
	.filter-actions {
		margin-top: 1rem;
	}
</style>
