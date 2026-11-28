/* PARIS cashier screen service worker (served at /paris-pos-sw.js by paris_erp/sw.py, scope /desk/paris-pos).
 * It only keeps the screen itself loadable when the branch internet drops: the desk page HTML, the desk's static
 * files and the Page doctype description. Sales data never goes through here: the screen keeps its offline data
 * and its queue of unsent invoices in IndexedDB (paris_pos.js).
 * The cache name carries the server build version (?v= on the worker URL). When the version changes, a new worker
 * is installed and every older cache is deleted on activate, so stale files can never mix with a newer server. */
/* eslint-env serviceworker */
const PREFIX = "paris-pos-shell::";
const VERSION = new URL(self.location.href).searchParams.get("v") || "0";
const CACHE = PREFIX + VERSION;
const PAGE = "/desk/paris-pos";

self.addEventListener("install", (event) => {
	self.skipWaiting();
});

self.addEventListener("activate", (event) => {
	event.waitUntil(
		caches
			.keys()
			.then((keys) => Promise.all(keys.filter((k) => k.startsWith(PREFIX) && k !== CACHE).map((k) => caches.delete(k))))
			.then(() => self.clients.claim())
	);
});

function isShellGet(url) {
	return (
		url.pathname.startsWith("/assets/") ||
		url.pathname.startsWith("/files/") ||
		(url.pathname === "/api/method/frappe.desk.form.load.getdoctype" && url.searchParams.get("doctype") === "Page")
	);
}

// jQuery adds "_=<timestamp>" to desk GET calls (cache: false); the cache key leaves it out.
function apiKey(u) {
	const url = new URL(u, self.location.origin);
	url.searchParams.delete("_");
	return url.pathname + "?" + url.searchParams.toString();
}

async function put(key, response) {
	// a redirect (for example to /login after the session ended) is never kept as the screen
	if (response && response.ok && !response.redirected && response.type !== "opaque") {
		const cache = await caches.open(CACHE);
		await cache.put(key, response.clone());
	}
	return response;
}

async function networkFirst(request, key) {
	try {
		const response = await fetch(request);
		return await put(key || request, response);
	} catch (e) {
		const cached = await caches.match(key || request, { cacheName: CACHE });
		if (cached) return cached;
		throw e;
	}
}

async function cacheFirst(request) {
	const cached = await caches.match(request, { cacheName: CACHE });
	if (cached) {
		// refresh quietly while online; a failure (offline) is ignored
		fetch(request).then((r) => put(request, r)).catch(() => {});
		return cached;
	}
	return put(request, await fetch(request));
}

self.addEventListener("fetch", (event) => {
	const request = event.request;
	if (request.method !== "GET") return;
	const url = new URL(request.url);
	if (url.origin !== self.location.origin) return;
	if (request.mode === "navigate" && url.pathname.startsWith(PAGE)) {
		event.respondWith(
			networkFirst(request, PAGE).catch(
				() =>
					new Response(
						'<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><body style="font-family:sans-serif;padding:2em">' +
							"<h2>لا يوجد اتصال بالإنترنت</h2><p>افتح شاشة الكاشير مرة واحدة على الأقل والإنترنت متصل حتى تعمل بدونه.</p></body></html>",
						{ headers: { "Content-Type": "text/html; charset=utf-8" } }
					)
			)
		);
		return;
	}
	if (url.pathname.startsWith("/api/")) {
		if (isShellGet(url)) event.respondWith(networkFirst(request, apiKey(url)));
		return;
	}
	if (isShellGet(url)) event.respondWith(cacheFirst(request));
});

// The page sends the files it loaded before the worker took control (the first visit), so they are kept too.
self.addEventListener("message", (event) => {
	const data = event.data || {};
	if (data.type !== "paris-pos-precache") return;
	const urls = (data.urls || []).filter((u) => {
		try {
			const url = new URL(u, self.location.origin);
			return url.origin === self.location.origin && (isShellGet(url) || url.pathname === PAGE);
		} catch (e) {
			return false;
		}
	});
	event.waitUntil(
		caches.open(CACHE).then((cache) =>
			Promise.all(
				urls.map((u) => {
					const url = new URL(u, self.location.origin);
					const key = url.pathname === PAGE ? PAGE : url.pathname.startsWith("/api/") ? apiKey(url) : u;
					return fetch(u, { credentials: "same-origin" })
						.then((r) => (r.ok ? cache.put(key, r) : null))
						.catch(() => null);
				})
			).then(() => event.source && event.source.postMessage({ type: "paris-pos-precached", count: urls.length, cache: CACHE }))
		)
	);
});
