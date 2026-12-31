// Push subscription: subscribe, register the device, save the switches, test, turn off.
(function () {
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

  function enable() {
    if (!supported || !key) return setState("unsupported");
    return Notification.requestPermission()
      .then((permission) => {
        if (permission !== "granted") {
          setState("denied");
          return null;
        }
        return registration()
          .then((reg) =>
            reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(key) }),
          )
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

  if (!supported || !key) return setState("unsupported");
  setState("off");
  navigator.serviceWorker
    .getRegistration("/")
    .then((reg) => (reg ? reg.pushManager.getSubscription() : null))
    .then((sub) => {
      if (sub && Notification.permission === "granted") setState("on");
    })
    .catch(() => {});
})();
