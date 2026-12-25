
    window.addEventListener("DOMContentLoaded", function () {
      DeyttReveal.init();
      var hero = document.querySelector(".speed-hero");
      if (hero) DeyttDither.attach(hero, "page");
    });
  