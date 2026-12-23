// Apply the saved theme before first paint (no flash). A separate file because the CSP forbids inline scripts.
const saved = localStorage.getItem("prag-theme");
if (saved === "dark" || (!saved && matchMedia("(prefers-color-scheme: dark)").matches)) document.documentElement.classList.add("dark");
