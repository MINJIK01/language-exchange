document.querySelectorAll("[data-invite]").forEach(function (box) {
  var link = box.querySelector("[data-invite-link]");
  var copy = box.querySelector("[data-invite-copy]");
  var share = box.querySelector("[data-invite-share]");
  var status = box.querySelector("[data-invite-status]");

  function copied() {
    status.textContent = box.getAttribute("data-copied");
  }

  copy.addEventListener("click", function () {
    link.focus();
    link.select();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(link.value).then(copied, function () {});
      return;
    }
    try {
      if (document.execCommand("copy")) copied();
    } catch (e) {
      // The link stays selected so it can be copied by hand.
    }
  });

  if (navigator.share) {
    share.hidden = false;
    share.addEventListener("click", function () {
      var data = {
        title: box.getAttribute("data-share-title"),
        text: box.getAttribute("data-share-text"),
        url: link.value,
      };
      try {
        Promise.resolve(navigator.share(data)).catch(function () {});
      } catch (e) {
        // Closing the share sheet is not an error.
      }
    });
  }
});
