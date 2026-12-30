(function () {
  if (!window.location || !window.fetch) return;

  function abs(url) {
    try {
      return new URL(url, location.href);
    } catch (e) {
      return null;
    }
  }

  function previousUrl() {
    var nav = window.navigation;
    if (!nav || !nav.entries || nav.currentEntry == null) return null;
    var entries = nav.entries();
    var i = nav.currentEntry.index;
    return i > 0 && entries[i - 1] ? entries[i - 1].url : null;
  }

  function same(a, b) {
    return a && b && a.origin === b.origin && a.pathname + a.search === b.pathname + b.search;
  }

  function isUp(url) {
    var u = abs(url);
    if (!u || u.origin !== location.origin) return false;
    var p = u.pathname.replace(/\/$/, "");
    return p !== "" && location.pathname.indexOf(p + "/") === 0;
  }

  // 위 화면이면 기록을 한 칸 되돌리고, 아니면 현재 기록을 바꿔 쌓이지 않게 한다.
  function go(url, up) {
    var target = abs(url);
    if (!target) return;
    if (up) {
      var prev = previousUrl();
      if (prev && same(abs(prev), target)) {
        history.back();
        return;
      }
    }
    location.replace(target.href);
  }

  function plainClick(e, a) {
    return (
      !e.defaultPrevented &&
      e.button === 0 &&
      !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) &&
      !a.target &&
      !a.hasAttribute("download") &&
      abs(a.href) &&
      abs(a.href).origin === location.origin
    );
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || !plainClick(e, a)) return;
    var inNav = a.closest(".bottom-nav");
    var up = a.hasAttribute("data-nav-up") || isUp(a.getAttribute("href"));
    if (!inNav && !up) return;
    e.preventDefault();
    go(a.href, up);
  });

  function showError(form, message) {
    var note = form.querySelector("[data-nav-alert]");
    if (!note) {
      note = document.createElement("p");
      note.className = "error";
      note.setAttribute("role", "alert");
      note.setAttribute("data-nav-alert", "");
      form.insertBefore(note, form.firstChild);
    }
    note.textContent = message;
  }

  function lock(form, locked) {
    form.querySelectorAll("button, input[type=submit]").forEach(function (b) {
      b.disabled = locked;
    });
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form.matches || !form.matches("form")) return;
    if (form.hasAttribute("data-nav-skip") || form.querySelector("input[type=password]")) return;
    if ((form.method || "").toLowerCase() !== "post" || form.target) return;
    if (form.enctype === "multipart/form-data" || !window.URLSearchParams || !window.FormData) return;
    var action = abs(form.getAttribute("action") || location.href);
    if (!action || action.origin !== location.origin) return;
    if (form.dataset.navBusy) {
      e.preventDefault();
      return;
    }

    var data = new URLSearchParams(new FormData(form));
    if (e.submitter && e.submitter.name) data.append(e.submitter.name, e.submitter.value);
    e.preventDefault();
    form.dataset.navBusy = "1";
    lock(form, true);

    fetch(action.href, {
      method: "POST",
      body: data,
      credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    }).then(
      function (res) {
        if (res.redirected) {
          markSaved();
          var dest = abs(res.url);
          go(res.url, dest && isUp(dest.href));
          return;
        }
        return res.text().then(function (html) {
          document.open();
          document.write(html);
          document.close();
        });
      },
      function () {
        delete form.dataset.navBusy;
        lock(form, false);
        showError(form, document.body.getAttribute("data-nav-error") || "");
      }
    );
  });

  // 저장한 뒤에는 이전 화면이 캐시에 남아 있을 수 있어, 되돌아오면 새로 불러온다.
  function markSaved() {
    try {
      sessionStorage.setItem("navSaved", "1");
    } catch (e) {}
  }

  function wasSaved() {
    try {
      return sessionStorage.getItem("navSaved") === "1";
    } catch (e) {
      return false;
    }
  }

  window.addEventListener("pageshow", function (e) {
    var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
    var back = e.persisted || (nav && nav.type === "back_forward");
    if (back && wasSaved()) {
      try {
        sessionStorage.removeItem("navSaved");
      } catch (err) {}
      location.reload();
      return;
    }
    if (!e.persisted) return;
    // 뒤로 가기 캐시에서 복원된 화면은 오래됐을 수 있어 새로 불러온다.
    location.reload();
  });

  // 안내가 화면에 그려진 뒤 주소에서 saved만 지워, 새로고침·되돌아왔을 때 안내가 다시 나오지 않게 한다.
  // page 같은 다른 쿼리는 그대로 둔다.
  function clearSaved() {
    if (!window.URLSearchParams || !history.replaceState) return;
    var url = new URL(location.href);
    if (!url.searchParams.has("saved")) return;
    url.searchParams.delete("saved");
    history.replaceState(history.state, "", url.pathname + url.search + url.hash);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      requestAnimationFrame(clearSaved);
    });
  } else {
    requestAnimationFrame(clearSaved);
  }
})();
