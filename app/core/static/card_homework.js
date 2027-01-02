(function () {
  var form = document.querySelector("[data-card-homework]");
  if (!form) return;
  var max = +form.dataset.max;
  var recent = +form.dataset.recent;
  var boxes = Array.prototype.slice.call(form.querySelectorAll('input[name="card_ids"]'));
  var count = form.querySelector("[data-count]");

  function update() {
    var n = boxes.filter(function (b) { return b.checked; }).length;
    count.textContent = form.dataset.picked.replace("{count}", n);
  }

  function pick(chosen) {
    boxes.forEach(function (b) { b.checked = false; });
    chosen.slice(0, max).forEach(function (b) { b.checked = true; });
    update();
  }

  // 목록은 새 카드부터이다. 단추는 스크립트가 있을 때만 보인다.
  Array.prototype.forEach.call(form.querySelectorAll("[data-pick]"), function (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      if (button.dataset.pick === "recent") pick(boxes.slice(0, recent));
      else pick(boxes.filter(function (b) { return b.hasAttribute("data-empty"); }));
    });
  });
  form.addEventListener("change", update);
  update();
})();
