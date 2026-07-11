"""Browser-facing auth pages in the app's Firefly glass design.

CSS mirror of the Flutter auth chrome (MeshLink-App `lib/auth/auth_chrome.dart`
and `lib/ui/firefly/`): the glowing firefly logo + FIREFLY wordmark over the
night gradient, with one frosted glass card holding the content. Tokens are
the `FfColors` dark/light palettes; dark is the default and light follows
`prefers-color-scheme`. No templates, no static assets — each page is one
self-contained HTML string, same as the rest of this backend.
"""

# Failure text color — matches `authErrorColor` in the app.
_ERROR_COLOR = "#FF8A80"

# The firefly mark: two wings, head, thorax, glowing tail — same 32x32
# geometry as the app's _FireflyPainter (ellipse rotations included).
_LOGO_SVG = """\
<svg class="logo" width="64" height="64" viewBox="0 0 32 32" aria-hidden="true">
  <ellipse cx="10.5" cy="11" rx="3.4" ry="7" fill="var(--wing)"
           transform="rotate(-34 10.5 11)"/>
  <ellipse cx="21.5" cy="11" rx="3.4" ry="7" fill="var(--wing)"
           transform="rotate(34 21.5 11)"/>
  <circle cx="16" cy="7.5" r="2.6" fill="var(--body-fill)"/>
  <ellipse cx="16" cy="14" rx="3.6" ry="5" fill="var(--body-fill)"/>
  <circle cx="16" cy="22.5" r="7.5" fill="var(--accent-glow)" filter="url(#tail-glow)"/>
  <circle cx="16" cy="22.5" r="5" fill="var(--accent)"/>
  <defs><filter id="tail-glow" x="-100%" y="-100%" width="300%" height="300%">
    <feGaussianBlur stdDeviation="3.5"/>
  </filter></defs>
</svg>"""

_CSS = """\
:root {
  --bg-0: #0B0D13; --bg-1: #10131C; --bg-2: #141826;
  --text: #EEF0F5;
  --dim: rgba(238, 240, 245, .56);
  --faint: rgba(238, 240, 245, .30);
  --glass-lo: rgba(255, 255, 255, .03);
  --glass2-hi: rgba(255, 255, 255, .14);
  --stroke: rgba(255, 255, 255, .11);
  --stroke2: rgba(255, 255, 255, .20);
  --edge: rgba(255, 255, 255, .22);
  --shadow: 0 12px 30px rgba(2, 3, 8, .45);
  --accent: #E6B34D;
  --accent-soft: rgba(230, 179, 77, .13);
  --accent-line: rgba(230, 179, 77, .40);
  --accent-glow: rgba(230, 179, 77, .40);
  --accent-ink: #181104;
  --body-fill: #3D4358;
  --wing: rgba(255, 255, 255, .35);
  --logo-hi: rgba(255, 255, 255, .96);
  --logo-lo: rgba(255, 255, 255, .42);
  --error: %(error)s;
}
@media (prefers-color-scheme: light) {
  :root {
    --bg-0: #EFF0F3; --bg-1: #E9EBEF; --bg-2: #E3E7EE;
    --text: #1D2130;
    --dim: rgba(29, 33, 48, .58);
    --faint: rgba(29, 33, 48, .32);
    --glass-lo: rgba(255, 255, 255, .40);
    --glass2-hi: rgba(255, 255, 255, .94);
    --stroke: rgba(29, 33, 48, .10);
    --stroke2: rgba(29, 33, 48, .18);
    --edge: rgba(255, 255, 255, .95);
    --shadow: 0 12px 30px rgba(50, 55, 80, .13);
    --accent: #A97B1E;
    --accent-soft: rgba(169, 123, 30, .11);
    --accent-line: rgba(169, 123, 30, .38);
    --accent-glow: rgba(220, 160, 40, .40);
    --accent-ink: #FFFFFF;
    --body-fill: #565E7C;
    --wing: rgba(255, 255, 255, .90);
    --logo-hi: rgba(29, 33, 48, .92);
    --logo-lo: rgba(29, 33, 48, .45);
    --error: #C62828;
  }
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  min-height: 100vh;
  font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        Helvetica, Arial, sans-serif;
  color: var(--text);
  background: linear-gradient(180deg, var(--bg-0) 0%%, var(--bg-1) 55%%,
              var(--bg-2) 100%%) fixed;
  display: flex; align-items: center; justify-content: center;
  padding: 40px 24px;
}
.shell { width: 100%%; max-width: 380px; text-align: center; }
.wordmark {
  margin-top: 12px;
  font-size: 22px; font-weight: 700; letter-spacing: 6px;
  background: linear-gradient(180deg, var(--logo-hi), var(--logo-lo));
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.subtitle { margin-top: 5px; font-size: 11px; color: var(--dim); }
.card {
  margin-top: 26px; padding: 22px 22px 20px;
  border-radius: 28px;
  border: 1px solid var(--stroke2);
  background: linear-gradient(135deg, var(--glass2-hi), var(--glass-lo));
  box-shadow: inset 0 1px 0 var(--edge), var(--shadow);
  -webkit-backdrop-filter: blur(28px); backdrop-filter: blur(28px);
  text-align: left;
}
.card h1 { font-size: 17px; font-weight: 700; }
.badge {
  width: 64px; height: 64px; margin: 4px auto 16px;
  border-radius: 50%%;
  background: var(--accent-soft);
  border: 1px solid var(--accent-line);
  box-shadow: 0 0 24px var(--accent-glow);
  display: flex; align-items: center; justify-content: center;
  color: var(--accent);
}
.badge.error {
  border-color: var(--error);
  box-shadow: none;
  color: var(--error);
}
.card p { margin-top: 12px; font-size: 13px; color: var(--dim); }
.center { text-align: center; }
.field {
  margin-top: 12px; padding: 0 14px;
  display: flex; align-items: center; gap: 10px;
  background: var(--glass-lo);
  border: 1px solid var(--stroke);
  border-radius: 14px;
}
.field svg { flex: none; color: var(--faint); }
.field input {
  flex: 1; min-width: 0; padding: 14px 0;
  font: inherit; color: var(--text);
  background: none; border: none; outline: none;
  caret-color: var(--accent);
}
.field input::placeholder { color: var(--faint); }
button {
  width: 100%%; margin-top: 16px; padding: 13px;
  font: inherit; font-weight: 700; color: var(--accent-ink);
  background: var(--accent);
  border: none; border-radius: 16px;
  box-shadow: 0 0 16px var(--accent-glow);
  cursor: pointer;
}
button:disabled { opacity: .6; cursor: default; }
.notice { margin-top: 10px; font-size: 12px; color: var(--error); }
.notice:empty { display: none; }
.spinner {
  width: 18px; height: 18px; margin: 0 auto;
  border: 2px solid var(--accent-ink); border-top-color: transparent;
  border-radius: 50%%;
  animation: spin .8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
""" % {"error": _ERROR_COLOR}

_CHECK_ICON = """\
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor"
     stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
  <path d="M20 6 9 17l-5-5"/>
</svg>"""

_CROSS_ICON = """\
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor"
     stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
  <path d="M18 6 6 18M6 6l12 12"/>
</svg>"""

_LOCK_ICON = """\
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor"
     stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <rect x="4" y="11" width="16" height="10" rx="2"/>
  <path d="M8 11V7a4 4 0 0 1 8 0v4"/>
</svg>"""

# 19px faint leading icon for the input capsules (the app's AuthField).
_KEY_ICON = """\
<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor"
     stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <circle cx="8" cy="15" r="4"/>
  <path d="m10.85 12.15 8.5-8.5M18 5l2 2M15 8l2 2"/>
</svg>"""


def _page(title: str, card: str, script: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>{title} — Firefly</title>
<style>{_CSS}</style>
</head>
<body>
<div class="shell">
{_LOGO_SVG}
<div class="wordmark">FIREFLY</div>
<div class="subtitle">MeshLink account</div>
<div class="card">
{card}
</div>
</div>
{script}
</body>
</html>"""


def verify_success_page() -> str:
    return _page("Email verified", f"""\
<div class="badge">{_CHECK_ICON}</div>
<h1 class="center">Email verified</h1>
<p class="center">You can now log in to MeshLink from the app.</p>""")


def verify_failure_page() -> str:
    return _page("Link invalid or expired", f"""\
<div class="badge error">{_CROSS_ICON}</div>
<h1 class="center">Link invalid or expired</h1>
<p class="center">Request a new verification email from the app.</p>""")


def reset_password_page() -> str:
    """The emailed reset link's landing page: a form that POSTs the token
    (read client-side from the query string, never embedded in the HTML) and
    new password to the JSON endpoint."""
    card = f"""\
<div class="badge">{_LOCK_ICON}</div>
<h1 class="center">Reset your password</h1>
<p class="center">Choose a new password for your MeshLink account.</p>
<form id="form">
  <div class="field">{_KEY_ICON}<input id="pw" type="password"
    placeholder="New password (min 8 characters)" minlength="8" maxlength="128"
    autocomplete="new-password" required autofocus></div>
  <div class="field">{_KEY_ICON}<input id="pw2" type="password"
    placeholder="Confirm new password" minlength="8" maxlength="128"
    autocomplete="new-password" required></div>
  <button id="submit" type="submit">Reset password</button>
  <div class="notice" id="notice"></div>
</form>
<div id="done" class="center" hidden>
  <p>Password reset. You can now log in to MeshLink with your new
  password. Other devices have been signed out.</p>
</div>"""
    script = """\
<script>
const form = document.getElementById('form');
const notice = document.getElementById('notice');
const token = new URLSearchParams(location.search).get('token');
form.addEventListener('submit', async (e) => {
  e.preventDefault();
  notice.textContent = '';
  const pw = document.getElementById('pw').value;
  if (pw !== document.getElementById('pw2').value) {
    notice.textContent = 'Passwords do not match.';
    return;
  }
  if (!token) {
    notice.textContent = 'Missing reset token — open the link from your email again.';
    return;
  }
  const btn = document.getElementById('submit');
  btn.disabled = true;
  btn.innerHTML = '<div class="spinner"></div>';
  try {
    const res = await fetch('/auth/reset-password', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token, new_password: pw}),
    });
    if (res.ok) {
      form.hidden = true;
      document.getElementById('done').hidden = false;
      return;
    }
    const data = await res.json().catch(() => null);
    notice.textContent = (data && data.detail && String(data.detail)) ||
        'Something went wrong — try again.';
  } catch {
    notice.textContent = 'Network error — try again.';
  }
  btn.disabled = false;
  btn.textContent = 'Reset password';
});
</script>"""
    return _page("Reset password", card, script)
