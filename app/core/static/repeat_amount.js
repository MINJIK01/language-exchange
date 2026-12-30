(function () {
  var DAY = 86400000;

  function utc(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
    if (!m) return null;
    var t = Date.UTC(+m[1], +m[2] - 1, +m[3]);
    return isNaN(t) ? null : t;
  }

  // 시작일부터 목표 날짜(끝나는 날이 더 이르면 그날)까지 고른 요일마다 나눈 양. 서버의 amount_for와 같다.
  // days: 월요일이 0인 요일 번호 배열. 계산할 수 없으면 0.
  function repeatAmount(remaining, days, start, end, target) {
    var first = utc(start);
    var last = utc(target);
    var stop = end ? utc(end) : null;
    if (first === null || last === null || (end && stop === null)) return 0;
    if (stop !== null && stop < last) last = stop;
    var count = 0;
    for (var t = first; t <= last; t += DAY) {
      var wd = (new Date(t).getUTCDay() + 6) % 7;
      if (days.indexOf(wd) !== -1) count++;
    }
    if (remaining <= 0 || count <= 0) return 0;
    return Math.ceil(remaining / count);
  }

  window.repeatAmount = repeatAmount;

  function init() {
    var box = document.querySelector(".repeat-fields[data-remaining]");
    if (!box) return;
    var form = box.closest("form");
    var amount = form.querySelector('[name="per_amount"]');
    var initial = form.querySelector('[name="per_amount_initial"]');
    var hint = form.querySelector("[data-amount-hint]");
    if (!amount || !initial) return;
    var remaining = parseInt(box.getAttribute("data-remaining"), 10);
    var target = box.getAttribute("data-target");
    var edited = amount.value !== initial.value;

    amount.addEventListener("input", function () {
      edited = true;
    });

    function update() {
      var days = [];
      form.querySelectorAll('[name="weekdays"]').forEach(function (box) {
        if (box.checked) days.push(parseInt(box.value, 10));
      });
      var value = repeatAmount(
        remaining,
        days,
        form.querySelector('[name="start_date"]').value,
        form.querySelector('[name="end_date"]').value,
        target
      );
      if (hint) {
        hint.textContent =
          value > 0
            ? box.getAttribute("data-hint").replace("{amount}", value)
            : box.getAttribute("data-hint-empty");
      }
      if (value > 0 && !edited) {
        amount.value = String(value);
        initial.value = String(value);
      }
    }

    form.querySelectorAll('[name="weekdays"], [name="start_date"], [name="end_date"]').forEach(
      function (el) {
        el.addEventListener("change", update);
        el.addEventListener("input", update);
      }
    );
  }

  if (typeof document !== "undefined" && document.addEventListener) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
  }
})();
