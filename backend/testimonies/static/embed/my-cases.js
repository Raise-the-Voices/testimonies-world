/*
 * my-cases.js — the cases you follow, as a web component.
 *
 *   <rtv-my-cases data-up="<this app's URL>"
 *                    data-app="<this app's URL>">
 *     The cases the signed-in person follows, soonest renewal first. One
 *     row per case: the masked name, the status, how long since the last
 *     report, and the date the follow runs out.
 *
 * The component talks only to its own backend, given as `data-up`. It
 * writes nothing: no buttons, no requests but one read. With no answer
 * (no `data-up`, a refused or failed request) the card hides itself. With
 * an answer and no cases it says so and links to the page where a case is
 * picked; the answer is the same for a person who is signed out.
 *
 * Vanilla JS, no framework, no build step, no shadow DOM: the host page
 * styles it by tag name and by class name, with the host's theme variables.
 */
(function () {
	'use strict';

	if (window.__myCasesEmbedLoaded) return;
	window.__myCasesEmbedLoaded = true;

	// A follow that runs out in this many days or fewer is shown as a
	// warning.
	var RENEW_WARN_DAYS = 7;
	var DAY_MS = 24 * 60 * 60 * 1000;

	// The element's own attributes. `data-up` is the API to call;
	// `data-app` is the page the links point at.
	function up(host) {
		return (host.getAttribute('data-up') || '').replace(/\/+$/, '');
	}

	function appUrl(host) {
		return (host.getAttribute('data-app') || up(host)).replace(/\/+$/, '');
	}

	// A URL that is safe to put in an href.
	function safeUrl(url) {
		return typeof url === 'string' && /^https?:\/\//i.test(url);
	}

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined && text !== null) node.textContent = text;
		return node;
	}

	function staleText(days) {
		if (days === null || days === undefined) return 'No report yet';
		if (days === 1) return '1 day since last report';
		return days + ' days since last report';
	}

	function statusText(entry) {
		if (entry.status_label) return entry.status_label;
		if (!entry.status) return '';
		return entry.status.charAt(0).toUpperCase() + entry.status.slice(1);
	}

	// "2026-07-24" as a date in the local day, so the day count does not
	// shift with the time zone. Anything else is not a date.
	function parseDay(iso) {
		var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(typeof iso === 'string' ? iso : '');
		if (!m) return null;
		return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
	}

	// Whole days from today to the given day. Negative once it has passed.
	function daysUntil(day, now) {
		var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
		return Math.round((day.getTime() - today.getTime()) / DAY_MS);
	}

	// The same words the case page uses for "Yours until": en-GB, day first
	// ("19 Jan 2027"), in UTC so the day never shifts. `day` is a local-day
	// Date, so its parts are re-read as a UTC day.
	function renewText(day) {
		var utc = new Date(Date.UTC(day.getFullYear(), day.getMonth(), day.getDate()));
		return 'Renew by ' + utc.toLocaleDateString('en-GB', {
			day: 'numeric',
			month: 'short',
			year: 'numeric',
			timeZone: 'UTC',
		});
	}

	// Soonest expiry first. A row with no readable date goes last.
	function byExpiry(a, b) {
		var da = parseDay(a.adoption_expires_on);
		var db = parseDay(b.adoption_expires_on);
		if (da && db) return da.getTime() - db.getTime();
		if (da) return -1;
		if (db) return 1;
		return 0;
	}

	function renderRow(host, entry, now) {
		var row = el('div', 'my-cases-row');

		var label = entry.display_name || 'A case';
		var url = appUrl(host) + '/persons/' + entry.id;
		if (safeUrl(url)) {
			var link = document.createElement('a');
			link.className = 'my-cases-name';
			link.href = url;
			link.textContent = label;
			row.appendChild(link);
		} else {
			row.appendChild(el('span', 'my-cases-name', label));
		}

		var status = statusText(entry);
		if (status) row.appendChild(el('span', 'my-cases-status', status));

		// The server's severity, as sent. No report yet is serious.
		var never = entry.days_since_last_report === null
			|| entry.days_since_last_report === undefined;
		var severity = never ? 'serious' : entry.severity;
		var stale = el('span', 'my-cases-stale');
		if (severity) stale.className = 'my-cases-stale my-cases-' + severity;
		var dot = el('span', 'my-cases-dot');
		if (severity) dot.className = 'my-cases-dot my-cases-' + severity;
		dot.setAttribute('aria-hidden', 'true');
		stale.appendChild(dot);
		stale.appendChild(document.createTextNode(staleText(entry.days_since_last_report)));
		row.appendChild(stale);

		var day = parseDay(entry.adoption_expires_on);
		if (day) {
			var soon = daysUntil(day, now) <= RENEW_WARN_DAYS;
			row.appendChild(el('span', soon ? 'my-cases-renew my-cases-warn' : 'my-cases-renew', renewText(day)));
		}

		return row;
	}

	// The link to the page where a person picks a case. Left out when the
	// address is not a safe URL.
	function findLink(host) {
		var url = appUrl(host) + '/watchdog';
		if (!safeUrl(url)) return null;
		var link = el('a', 'my-cases-find', 'Find a case to follow \u2192');
		link.href = url;
		return link;
	}

	function render(host, entries) {
		host.textContent = '';
		var now = new Date();
		var list = el('div', 'my-cases-list');
		entries.slice().sort(byExpiry).forEach(function (entry) {
			list.appendChild(renderRow(host, entry, now));
		});
		host.appendChild(list);
		var find = findLink(host);
		if (find) host.appendChild(find);
	}

	// An answer with no cases in it. True for a person who follows none and
	// for one who is signed out: the server answers both the same way.
	function renderEmpty(host) {
		host.textContent = '';
		var empty = el('div', 'my-cases-empty');
		empty.appendChild(el('p', null,
			'You are not following any case yet. Open a case that needs a voice '
			+ 'and press \u201cAdopt this case\u201d.'));
		host.appendChild(empty);
		var find = findLink(host);
		if (find) host.appendChild(find);
	}

	function hide(host) {
		host.hidden = true;
		host.textContent = '';
	}

	function load(host) {
		var base = up(host);
		if (!base) {
			hide(host);
			return;
		}
		fetch(base + '/api/persons/attention/?adopted=1', {
			credentials: 'include',
			headers: { 'Accept': 'application/json' },
		}).then(function (response) {
			if (!response.ok) throw new Error('status ' + response.status);
			return response.json();
		}).then(function (payload) {
			var entries = (payload && payload.entries) || [];
			host.hidden = false;
			if (!entries.length) {
				renderEmpty(host);
				return;
			}
			render(host, entries);
		}).catch(function () {
			hide(host);
		});
	}

	function define() {
		if (customElements.get('rtv-my-cases')) return;
		customElements.define('rtv-my-cases', class extends HTMLElement {
			connectedCallback() {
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
