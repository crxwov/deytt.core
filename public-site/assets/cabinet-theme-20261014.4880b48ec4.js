// Cabinet appearance is independent of the public website's saved theme.
try {
  if (localStorage.getItem("deytt-cabinet-theme") === "dark") document.documentElement.dataset.theme = "dark";
} catch (e) {}
