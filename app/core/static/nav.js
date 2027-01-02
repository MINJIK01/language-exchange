(function () {
  if (!window.location || !window.fetch) return;

  function abs(url) {
    try {
      return new URL(url, location.href);
    } catch (e) {
      return null;
    }
  }

  // saved·next를 뺀 나머지(origin, pathname, 다른 쿼리)가 같으면 같은 화면이다.
  function key(u) {
    var q = new URLSearchParams(u.search);
    q.delete("saved");
    q.delete("next");
    var rest = q.toString();
    return u.origin + u.pathname + (rest ? "?" + rest : "");
  }

  function same(a, b) {
    return !!(a && b && key(a) === key(b));
  }

  // 앞 기록에서 가까운 쪽부터 같은 화면을 찾아 현재 기록과의 거리를 돌려준다. 없으면 0.
  function stepsBack(target) {
    var nav = window.navigation;
    if (!nav || !nav.entries || nav.currentEntry == null) return 0;
    var entries = nav.entries();
    var i = nav.currentEntry.index;
    for (var j = i - 1; j >= 0; j--) {
      if (entries[j] && entries[j].url && same(abs(entries[j].url), target)) return i - j;
    }
    return 0;
  }

  function isUp(url) {
    var u = abs(url);
    if (!u || u.origin !== location.origin) return false;
    var p = u.pathname.replace(/\/$/, "");
    return p !== "" && location.pathname.indexOf(p + "/") === 0;
  }

  // 가려는 화면이 앞 기록에 있으면 그 자리로 되돌아가고, 없으면 현재 기록을 바꿔 쌓이지 않게 한다.
  function go(url) {
    var target = abs(url);
    if (!target) return;
    var n = stepsBack(target);
    if (n > 0) {
      try {
        sessionStorage.setItem("navResult", target.href);
      } catch (e) {}
      history.go(-n);
      return;
    }
    var here = abs(location.href);
    location.replace(target.href);
    // 해시만 다른 주소로는 페이지를 다시 불러오지 않으므로, 새로 저장된 내용이 보이게 직접 불러온다.
    if (here && target.hash && here.href.split("#")[0] === target.href.split("#")[0]) location.reload();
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
    closeMenus(e.target);
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || !plainClick(e, a)) return;
    var inNav = a.closest(".bottom-nav");
    var up = a.hasAttribute("data-nav-up") || isUp(a.getAttribute("href"));
    if (!inNav && !up) return;
    e.preventDefault();
    go(a.href);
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
    var by = e.submitter;
    // 누른 버튼을 알 수 없는데 formaction 버튼이 있으면 주소를 알 수 없으니 브라우저가 보내게 둔다.
    if (!by && form.querySelector("[formaction]")) return;
    var action = abs((by && by.getAttribute("formaction")) || form.getAttribute("action") || location.href);
    if (!action || action.origin !== location.origin) return;
    if (form.dataset.navBusy) {
      e.preventDefault();
      return;
    }

    var hash = form.getAttribute("data-nav-hash");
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
          // fetch의 res.url에는 해시가 빠져 있어 폼의 data-nav-hash로 다시 붙인다.
          go(hash ? res.url.split("#")[0] + "#" + hash : res.url);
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

  // 돌아온 화면이 저장 결과 화면과 같으면 결과 주소로 바꾸고, 그 밖의 뒤로 가기 화면은 새로 불러온다.
  function takeResult() {
    try {
      var v = sessionStorage.getItem("navResult");
      sessionStorage.removeItem("navResult");
      return v;
    } catch (e) {
      return null;
    }
  }

  window.addEventListener("pageshow", function (e) {
    var result = abs(takeResult());
    if (result && same(abs(location.href), result)) {
      location.replace(result.href);
      return;
    }
    var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
    if (e.persisted || (nav && nav.type === "back_forward")) location.reload();
  });

  // 안내가 화면에 그려진 뒤 주소에서 saved·added만 지워, 새로고침·되돌아왔을 때 안내가 다시 나오지 않게 한다.
  // page 같은 다른 쿼리는 그대로 둔다.
  function clearSaved() {
    if (!window.URLSearchParams || !history.replaceState) return;
    var url = new URL(location.href);
    if (!url.searchParams.has("saved") && !url.searchParams.has("added")) return;
    url.searchParams.delete("saved");
    url.searchParams.delete("added");
    history.replaceState(history.state, "", url.pathname + url.search + url.hash);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      requestAnimationFrame(clearSaved);
    });
  } else {
    requestAnimationFrame(clearSaved);
  }

  // ⋯ 메뉴는 바깥을 누르거나 Esc를 누르면 닫힌다.
  function closeMenus(except, refocus) {
    if (!document.querySelectorAll) return;
    document.querySelectorAll("details.more[open]").forEach(function (d) {
      if (except && d.contains(except)) return;
      d.removeAttribute("open");
      var summary = refocus && d.querySelector("summary");
      if (summary && summary.focus) summary.focus();
    });
  }

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    closeMenus(null, true);
  });

  // 예전 알림의 #comments만 있는 주소는 댓글 접는 줄을 펼친다.
  function openComments() {
    if (location.hash !== "#comments") return;
    var d = document.getElementById("comments");
    if (d && d.tagName === "DETAILS") d.setAttribute("open", "");
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", openComments);
  else openComments();

  // 많을 때 접는 묶음은 펼친 상태를 이 탭에서만 기억해, 할 일을 열었다 돌아와도 이어진다.
  function keepPeeks() {
    var list = document.querySelectorAll ? document.querySelectorAll("details.peek-more") : [];
    list.forEach(function (d, i) {
      var k = "peek:" + location.pathname + location.search + ":" + i;
      try {
        if (sessionStorage.getItem(k) === "1") d.setAttribute("open", "");
      } catch (e) {}
      d.addEventListener("toggle", function () {
        try {
          if (d.open) sessionStorage.setItem(k, "1");
          else sessionStorage.removeItem(k);
        } catch (e) {}
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", keepPeeks);
  else keepPeeks();
})();

// 한마디 칸은 한 줄에서 시작해 쓰면 늘어납니다.
document.addEventListener("input", (event) => {
  const box = event.target;
  if (!(box instanceof HTMLTextAreaElement) || !box.classList.contains("comment-line")) return;
  box.style.height = "auto";
  box.style.height = box.scrollHeight + "px";
});
