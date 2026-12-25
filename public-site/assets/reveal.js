/* Scroll reveal — vanilla port of the React Bits FadeContent idea.
 * Public API: DeyttReveal.init(root) — binds [data-reveal] elements.
 * Usage: add data-reveal to a section/card; optional data-reveal-delay="120".
 * Elements start slightly shifted and transparent, then settle into view.
 * Falls back to no-op when IntersectionObserver is missing or the user
 * prefers reduced motion (elements stay fully visible immediately).
 */
(function () {
  "use strict";

  function init(root) {
    var scope = root || document;
    var nodes = Array.prototype.slice.call(scope.querySelectorAll("[data-reveal]"));
    if (!nodes.length) return;

    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (reduceMotion.matches || typeof IntersectionObserver !== "function") {
      return; /* Elements stay fully visible because the gate attribute is never set. */
    }

    /* The hidden state only applies once this attribute exists, so a failed
     * script load can never leave content invisible. */
    document.documentElement.setAttribute("data-reveal-ready", "");

    /* threshold 0 + negative bottom margin: fires as soon as the element top
     * enters the viewport, which also works for very tall elements. Elements
     * jumped past (anchor links) are above the viewport and must reveal too,
     * otherwise they would stay invisible until scrolled back. */
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        var passed = !entry.isIntersecting && entry.boundingClientRect.bottom < 0;
        if (!entry.isIntersecting && !passed) return;
        var el = entry.target;
        var delay = passed ? 0 : parseInt(el.dataset.revealDelay || "0", 10);
        window.setTimeout(function () { el.classList.add("is-revealed"); }, delay);
        observer.unobserve(el);
      });
    }, { threshold: 0, rootMargin: "0px 0px -10% 0px" });

    nodes.forEach(function (node) { observer.observe(node); });
  }

  window.DeyttReveal = { init: init };
}());
