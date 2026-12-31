// Push subscription: subscribe, register the device, save the switches, test, turn off.
(function (global) {
  // Pure helpers, kept apart so node can check them.
  function isOn(subscription, registered) {
    return Boolean(subscription) && Boolean(registered);
  }

  // Safari on iOS has no PushManager in a tab; only an app added to the home screen can turn notifications on.
  function needsHomeScreen(nav, media) {
    const ua = nav.userAgent || "";
    const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && nav.maxTouchPoints > 1);
    if (!ios || nav.standalone === true) return false;
    return !(media && media("(display-mode: standalone)").matches);
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { isOn, needsHomeScreen };
  if (typeof document === "undefined") return;

  const card = document.querySelector("[data-push]");
  const hint = document.querySelector("[data-push-hint]");
  const source = card || hint;
  if (!source) return;
  const supported = "serviceWorker" in navigator && "PushManager" in window;
  const key = source.getAttribute("data-push-key") || "";
  const registered = source.getAttribute("data-push-registered") === "1";
  const SLOW_MS = 3000;
  const HINT_CLOSED = "pushHintClosed";
  let busy = false;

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

  // The state (off, on, denied, ios, unsupported) and the last result text are kept apart,
  // so the switches stay while a test result is shown.
  function setState(name) {
    if (!card) return;
    card.setAttribute("data-push-state", name);
    card.hidden = name === "unsupported";
  }

  function setResult(name) {
    if (!card) return;
    if (name) card.setAttribute("data-push-result", name);
    else card.removeAttribute("data-push-result");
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

  function currentSubscription() {
    return navigator.serviceWorker
      .getRegistration("/")
      .then((reg) => (reg ? reg.pushManager.getSubscription() : null));
  }

  // Runs one action at a time; the buttons stay locked and "just a moment" shows after SLOW_MS.
  function exclusive(action) {
    if (busy) return Promise.resolve();
    busy = true;
    const buttons = card ? Array.from(card.querySelectorAll("button")) : [];
    buttons.forEach((b) => (b.disabled = true));
    setResult("");
    const timer = setTimeout(() => card && card.setAttribute("data-push-slow", "1"), SLOW_MS);
    const done = () => {
      clearTimeout(timer);
      if (card) card.removeAttribute("data-push-slow");
      buttons.forEach((b) => (b.disabled = false));
      busy = false;
    };
    return Promise.resolve()
      .then(action)
      .then(done, done);
  }

  function enable() {
    if (!supported || !key) return setState("unsupported");
    return exclusive(() =>
      Notification.requestPermission()
        .then((permission) => {
          if (permission !== "granted") {
            if (permission === "denied") setState("denied");
            else setResult("enable_failed");
            return null;
          }
          return registration()
            .then((reg) => subscribe(reg))
            .then((sub) => send("POST", "/push/devices", sub.toJSON()))
            .then(() => setState("on"));
        })
        .catch(() => setResult("enable_failed"))
    );
  }

  function disable() {
    if (!supported) return setState("unsupported");
    return exclusive(() =>
      currentSubscription()
        .then((sub) => (sub ? sub.unsubscribe() : null))
        .then(() => send("DELETE", "/push/devices"))
        .then(() => {
          setState("off");
          // A device turned off on purpose is a decided one; the hint stays away.
          closeHint();
        })
        .catch(() => setResult("disable_failed"))
    );
  }

  function test() {
    return exclusive(() =>
      send("POST", "/push/test")
        .then(() => setResult("sent"))
        .catch((e) => setResult(e.message === "429" ? "too_many" : "test_failed"))
    );
  }

  function savePref(input) {
    const wanted = input.checked;
    return send("PUT", "/push/prefs", { kind: input.getAttribute("data-push-kind"), enabled: wanted }).then(
      () => setResult(""),
      () => {
        input.checked = !wanted;
        setResult("pref_failed");
      }
    );
  }

  function hintClosed() {
    try {
      return localStorage.getItem(HINT_CLOSED) === "1";
    } catch (e) {
      return false;
    }
  }

  function closeHint() {
    try {
      localStorage.setItem(HINT_CLOSED, "1");
    } catch (e) {}
    if (hint) hint.hidden = true;
  }

  if (card) {
    card.querySelectorAll("[data-push-enable]").forEach((el) => el.addEventListener("click", enable));
    card.querySelectorAll("[data-push-disable]").forEach((el) => el.addEventListener("click", disable));
    card.querySelectorAll("[data-push-test]").forEach((el) => el.addEventListener("click", test));
    card.querySelectorAll("input[data-push-kind]").forEach((el) => el.addEventListener("change", () => savePref(el)));
  }
  if (hint) hint.querySelectorAll("[data-push-hint-close]").forEach((el) => el.addEventListener("click", closeHint));

  // Logging out also drops the browser subscription; a failure or more than a second must not hold the logout back.
  document.querySelectorAll('form[action="/logout"]').forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!supported || form.getAttribute("data-push-done")) return;
      event.preventDefault();
      const finish = () => {
        form.setAttribute("data-push-done", "1");
        // requestSubmit fires submit again, so nav.js still replaces the history entry.
        if (form.requestSubmit) form.requestSubmit();
        else form.submit();
      };
      const drop = currentSubscription().then((sub) => (sub ? sub.unsubscribe() : null));
      Promise.race([drop, new Promise((resolve) => setTimeout(resolve, 1000))]).catch(() => {}).then(finish);
    });
  });

  function detect() {
    if (!key) return Promise.resolve("unsupported");
    if (!supported) {
      return Promise.resolve(needsHomeScreen(navigator, window.matchMedia && window.matchMedia.bind(window)) ? "ios" : "unsupported");
    }
    if (typeof Notification !== "undefined" && Notification.permission === "denied") return Promise.resolve("denied");
    return currentSubscription().then(
      (sub) => {
        if (!isOn(sub, registered && Notification.permission === "granted")) return "off";
        // The browser may have changed the endpoint; match the server. The screen stays as it is on failure.
        send("POST", "/push/devices", sub.toJSON()).catch(() => {});
        return "on";
      },
      () => "off"
    );
  }

  detect().then((state) => {
    setState(state);
    if (hint && state === "off" && !hintClosed()) hint.hidden = false;
  });
})(this);
