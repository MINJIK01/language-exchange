// Service worker: shows pushes and opens the app on a click. No fetch handling, no caching.
const DEFAULT_BODY = __DEFAULT_BODY__;

function defaultBody() {
  const lang = String((self.navigator && self.navigator.language) || "ko").toLowerCase();
  if (lang.startsWith("zh")) return DEFAULT_BODY.zh;
  if (lang.startsWith("en")) return DEFAULT_BODY.en;
  return DEFAULT_BODY.ko;
}

function rootUrl() {
  return new URL("/", self.location.origin).href;
}

// Only an address on this origin is opened (returned absolute, so "//host" cannot escape); anything else becomes "/".
function sameOriginUrl(value) {
  try {
    const url = new URL(String(value), self.location.origin);
    if (url.origin !== self.location.origin) return rootUrl();
    return url.href;
  } catch (e) {
    return rootUrl();
  }
}

// Deadline and test pushes need only one; the others are one per kind and address, so a second task does not replace the first.
const KIND_ONLY = ["deadline", "test"];

function notificationTag(kind, href) {
  if (typeof kind !== "string" || !kind) return "";
  if (KIND_ONLY.indexOf(kind) >= 0) return kind;
  try {
    const parsed = new URL(href);
    return kind + ":" + parsed.pathname + parsed.search;
  } catch (e) {
    return "";
  }
}

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = {};
  }
  if (!data || typeof data !== "object") data = {};
  const body = typeof data.body === "string" && data.body ? data.body : defaultBody();
  const href = sameOriginUrl(data.url || "/");
  const options = { body, data: { url: href } };
  const tag = notificationTag(data.kind, href);
  if (tag) {
    options.tag = tag;
    options.renotify = true;
  }
  options.icon = "/static/icons/icon-192.png";
  const title = typeof data.title === "string" && data.title ? data.title : body;
  // A push must always show one notification, even when the payload could not be read.
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = sameOriginUrl((event.notification.data || {}).url || "/");
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const win of windows) {
        if (new URL(win.url).origin === self.location.origin && "navigate" in win) {
          return win
            .focus()
            .then((focused) => (focused || win).navigate(target))
            .catch(() => self.clients.openWindow(target));
        }
      }
      return self.clients.openWindow(target);
    }),
  );
});
