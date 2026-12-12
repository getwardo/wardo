// Copy buttons on the blog's code blocks (shown only when this script runs).
document.querySelectorAll(".code").forEach((box) => {
  const btn = box.querySelector(".copy");
  const code = box.querySelector("code");
  if (!btn || !code || !navigator.clipboard) return;
  btn.hidden = false;
  btn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(code.textContent);
      btn.textContent = "Copied";
    } catch {
      btn.textContent = "Select and copy";
    }
    setTimeout(() => { btn.textContent = "Copy"; }, 2000);
  });
});
