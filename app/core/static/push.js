// Push subscription: subscribe, register the device, save the switches, test, turn off.
(function (global) {
  // Pure helpers, kept apart so node can check them.
  function isOn(subscription, registered) {
    return Boolean(subscription) && Boolean(registered);
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { isOn };
  if (typeof document === "undefined") return;

  const root = document.querySelector("[data-push]");
  if (!root) return;
  const supported = "serviceWorker" in navigator && "PushManager" in window;
  const key = root.getAttribute("data-push-key") || "";

  function send(method, url, body) {
    return fetch(url, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then((r) => {
      if (!r.ok) throw new Error(String(r.status));
      return r;
    });
  }

  function toBytes(b64) {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }

  function setState(name) {
    root.setAttribute("data-push-state", name);
  }

  function registration() {
    return navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(() => navigator.serviceWorker.ready);
  }

  // A subscription made with another public key blocks subscribe(); drop it and try once more.
  function subscribe(reg) {
    const options = { userVisibleOnly: true, applicationServerKey: toBytes(key) };
    return reg.pushManager.subscribe(options).catch((e) => {
      if (!e || e.name !== "InvalidStateError") throw e;
      return reg.pushManager
        .getSubscription()
        .then((old) => (old ? old.unsubscribe() : null))
        .then(() => reg.pushManager.subscribe(options));
    });
  }

  function enable() {
    if (!supported || !key) return setState("unsupported");
    return Notification.requestPermission()
      .then((permission) => {
        if (permission !== "granted") {
          setState("denied");
          return null;
        }
        return registration()
          .then((reg) => subscribe(reg))
          .then((sub) => send("POST", "/push/devices", sub.toJSON()))
          .then(() => setState("on"));
      })
      .catch(() => setState("error"));
  }

  function disable() {
    if (!supported) return setState("unsupported");
    return navigator.serviceWorker
      .getRegistration("/")
      .then((reg) => (reg ? reg.pushManager.getSubscription() : null))
      .then((sub) => (sub ? sub.unsubscribe() : null))
      .then(() => send("DELETE", "/push/devices"))
      .then(() => setState("off"))
      .catch(() => setState("error"));
  }

  function test() {
    return send("POST", "/push/test")
      .then(() => setState("tested"))
      .catch((e) => setState(e.message === "429" ? "too_many" : "error"));
  }

  function savePref(input) {
    const wanted = input.checked;
    return send("PUT", "/push/prefs", { kind: input.getAttribute("data-push-kind"), enabled: wanted }).catch(() => {
      input.checked = !wanted;
      setState("error");
    });
  }

  root.querySelectorAll("[data-push-enable]").forEach((el) => el.addEventListener("click", enable));
  root.querySelectorAll("[data-push-disable]").forEach((el) => el.addEventListener("click", disable));
  root.querySelectorAll("[data-push-test]").forEach((el) => el.addEventListener("click", test));
  root.querySelectorAll("input[data-push-kind]").forEach((el) => el.addEventListener("change", () => savePref(el)));

  // Logging out also drops the browser subscription; a failure or more than a second must not hold the logout back.
  document.querySelectorAll('form[action="/logout"]').forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!supported || form.getAttribute("data-push-done")) return;
      event.preventDefault();
      const finish = () => {
        form.setAttribute("data-push-done", "1");
        form.submit();
      };
      const drop = navigator.serviceWorker
        .getRegistration("/")
        .then((reg) => (reg ? reg.pushManager.getSubscription() : null))
        .then((sub) => (sub ? sub.unsubscribe() : null));
      Promise.race([drop, new Promise((resolve) => setTimeout(resolve, 1000))]).catch(() => {}).then(finish);
    });
  });

  if (!supported || !key) return setState("unsupported");
  setState("off");
  const registered = root.getAttribute("data-push-registered") === "1";
  navigator.serviceWorker
    .getRegistration("/")
    .then((reg) => (reg ? reg.pushManager.getSubscription() : null))
    .then((sub) => {
      if (!isOn(sub, registered && Notification.permission === "granted")) return;
      setState("on");
      // The browser may have changed the endpoint; match the server. The screen stays as it is on failure.
      send("POST", "/push/devices", sub.toJSON()).catch(() => {});
    })
    .catch(() => {});
})(this);
