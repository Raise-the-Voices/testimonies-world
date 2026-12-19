/*
 * activity.js — the recent activity of the case database, as a web component.
 *
 *   <rtv-activity data-up="<this app's URL>"
 *                 data-app="<this app's URL>">
 *     The newest things that happened in the case database: a case opened, a
 *     report added, a case updated, a testimony published.
 *
 * The component talks only to its own backend, given as `data-up`. It
 * writes nothing, and it shows only what the backend gave it — the backend
 * has already masked the names. With nothing to show, the card hides itself.
 *
 * With `data-merge="1"` the component does not draw the rows itself: it
 * says what it found on an event on the page, and the page's own list draws
 * them. A page that has a list of its own uses this, so the same thing is
 * not shown twice.
 *
 * Vanilla JS, no framework, no build step, no shadow DOM: the host page
 * styles it by tag name and by class name.
 */
(function () {
	'use strict';

	if (window.__rtvActivityEmbedLoaded) return;
	window.__rtvActivityEmbedLoaded = true;

	// The element's own attributes. `data-up` is the API to call;
	// `data-app` is the page the links point at. Neither is hard-coded:
	// the same file works wherever the app is served from.
	function up(host) {
		return (host.getAttribute('data-up') || '').replace(/\/+$/, '');
	}

	function appUrl(host) {
		return (host.getAttribute('data-app') || up(host)).replace(/\/+$/, '');
	}

	// Whether the page's own list draws the rows, and this one only says what
	// it found.
	function merges(host) {
		return host.getAttribute('data-merge') === '1';
	}

	// A URL that is safe to put in an href. The backend builds the path;
	// this checks it before it is used.
	function safeUrl(url) {
		return typeof url === 'string' && /^https?:\/\//i.test(url);
	}

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined && text !== null) node.textContent = text;
		return node;
	}

	// How old a thing is, the way a dashboard shows it: "2h", "5h", "Tue",
	// "24 Jul". A time that cannot be read shows nothing.
	function ago(iso) {
		var then = Date.parse(iso);
		if (isNaN(then)) return '';
		var minutes = Math.floor((Date.now() - then) / 60000);
		if (minutes < 1) return 'now';
		if (minutes < 60) return minutes + 'm';
		var hours = Math.floor(minutes / 60);
		if (hours < 24) return hours + 'h';
		var days = Math.floor(hours / 24);
		if (days < 7) return new Date(then).toLocaleDateString(undefined, { weekday: 'short' });
		return new Date(then).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
	}

	// The line a person reads: who did it, what they did, and on which case.
	function lineText(entry) {
		var parts = [];
		if (entry.actor_name) parts.push(entry.actor_name);
		if (entry.detail) parts.push(entry.detail);
		if (entry.person_name) parts.push('on ' + entry.person_name);
		return parts.join(' ');
	}

	function renderRow(host, entry) {
		var row = el('div', 'act-row');

		var dot = el('span', 'act-dot act-dot-' + (entry.kind || 'case_opened'));
		dot.setAttribute('aria-hidden', 'true');
		row.appendChild(dot);

		var text = el('span', 'act-text');
		var words = lineText(entry);
		if (entry.url && safeUrl(appUrl(host) + entry.url)) {
			var link = document.createElement('a');
			link.className = 'act-title';
			link.href = appUrl(host) + entry.url;
			link.textContent = words;
			text.appendChild(link);
		} else {
			var title = el('span', 'act-title', words);
			text.appendChild(title);
		}
		row.appendChild(text);

		var when = el('time', 'act-when', ago(entry.occurred_at));
		if (entry.occurred_at) when.setAttribute('datetime', entry.occurred_at);
		row.appendChild(when);

		return row;
	}

	function render(host, entries) {
		host.textContent = '';
		var list = el('div', 'act-list');
		entries.forEach(function (entry) {
			list.appendChild(renderRow(host, entry));
		});
		host.appendChild(list);
	}

	// The entries, for a page that wants them in one list with the other
	// apps'. The browser puts them together: this app's backend is not
	// called by another app's backend.
	//
	// The links are made whole here: the backend gives a path on this app,
	// and a page that is not this app needs the whole address.
	function publish(host, entries) {
		var base = appUrl(host);
		var whole = entries.map(function (entry) {
			if (!entry.url || !safeUrl(base + entry.url)) return entry;
			var copy = {};
			Object.keys(entry).forEach(function (key) { copy[key] = entry[key]; });
			copy.url = base + entry.url;
			return copy;
		});
		document.dispatchEvent(new CustomEvent('rtv:activity', {
			detail: { entries: whole },
		}));
	}

	function hide(host) {
		// A card with nothing to show hides. No "Loading…", no empty
		// state, no sample rows.
		host.hidden = true;
		host.textContent = '';
	}

	function load(host) {
		var base = up(host);
		if (!base) {
			hide(host);
			return;
		}
		fetch(base + '/api/activity/', {
			credentials: 'include',
			headers: { 'Accept': 'application/json' },
		}).then(function (response) {
			if (!response.ok) throw new Error('status ' + response.status);
			return response.json();
		}).then(function (payload) {
			var entries = (payload && payload.entries) || [];
			if (!entries.length) {
				hide(host);
				return;
			}
			host.hidden = false;
			// The page's own list draws the rows when it merges: this one
			// only says what it found, so nothing is shown twice.
			if (!merges(host)) render(host, entries);
			publish(host, entries);
		}).catch(function () {
			hide(host);
		});
	}

	function define() {
		if (customElements.get('rtv-activity')) return;
		customElements.define('rtv-activity', class extends HTMLElement {
			connectedCallback() {
				// The browser calls this again when the element is moved on
				// the page. The data is read once.
				if (this.started) return;
				this.started = true;
				load(this);
			}
		});
	}

	if (document.readyState === 'loading') {
		document.addEventListener('DOMContentLoaded', define);
	} else {
		define();
	}
})();
