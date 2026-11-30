/* Admin login: toggle password visibility without losing the entered value. */

(() => {
  const input = document.getElementById("password");
  const toggle = document.getElementById("passwordToggle");
  if (!input || !toggle) return;

  const eye = toggle.querySelector(".password-eye");
  const eyeOff = toggle.querySelector(".password-eye-off");

  toggle.addEventListener("click", () => {
    const willShow = input.type === "password";
    input.type = willShow ? "text" : "password";
    toggle.setAttribute("aria-pressed", String(willShow));
    toggle.setAttribute("aria-label", willShow ? "Hide password" : "Show password");
    eye.hidden = willShow;
    eyeOff.hidden = !willShow;
    input.focus({ preventScroll: true });
  });
})();
