/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: service worker of web push notifications about new work items (apps/web/liviere/push)
// and alerts.
// Registered with the scope /liviere/push/: it controls no page, it only receives pushes and clicks, so it
// cannot clash with a service worker of the app at "/". Payload: { title, body, tag, url }.
// A notification with the same tag (one per project) replaces the previous one, so the notification centre keeps
// one entry per project. That does not stop the pop-ups: Windows shows the toast again on every replacement, even
// without `renotify`. A series of work items is therefore coalesced on the server into one push per project
// (LIVIERE_PUSH_COALESCE_SECONDS, apps/api/plane/liviere/push/signals.py).
// Alerts (apps/api/plane/liviere/alerts/notify.py) add `kind: "alert"`, a tag per alert and, for critical alerts,
// `renotify` (a repeat with the same tag rings again instead of replacing the notification silently) and
// `requireInteraction` (the notification stays until clicked). Open tabs get "liviere:alerts" for them.

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

const windowClients = () => self.clients.matchAll({ type: "window", includeUncontrolled: true });

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  const options = {
    body: data.body || "",
    tag: data.tag || undefined,
    icon: "/favicon/android-chrome-192x192.png",
    data: { url: data.url || "/" },
  };
  // `renotify` without a tag makes showNotification throw a TypeError
  if (data.renotify === true && options.tag) options.renotify = true;
  if (data.requireInteraction === true) options.requireInteraction = true;
  const show = self.registration.showNotification(data.title || "Plane", options);
  // Open tabs reload the "New" counter, or the alert badges for an alert
  const type = data.kind === "alert" ? "liviere:alerts" : "liviere:new-work-items";
  const tell = windowClients().then((clients) => {
    for (const client of clients) client.postMessage({ type });
  });
  event.waitUntil(Promise.all([show, tell]));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin);
  event.waitUntil(
    windowClients().then((clients) => {
      // A tab already showing the target is focused; otherwise a new one opens (opening the work item there
      // marks it as read). Pages outside the scope cannot be navigated by this worker.
      const open = clients.find((client) => client.url === url.href);
      return open ? open.focus() : self.clients.openWindow(url.href);
    })
  );
});
