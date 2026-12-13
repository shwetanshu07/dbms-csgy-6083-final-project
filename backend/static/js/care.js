// CARE Cruise Line: small shared behaviors for every page (docs/07_UI_STYLE_GUIDE.md).
// Loaded once by base.html. Add page-specific scripts in {% block scripts %} instead.
'use strict';

// <form data-submit-once>: disable its submit buttons after the first submit, so a
// double click cannot send the same booking or payment twice. The server still rejects
// duplicates; this only avoids the second request.
document.addEventListener('submit', (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.hasAttribute('data-submit-once')) return;
  if (form.dataset.submitted === 'true') {
    event.preventDefault();
    return;
  }
  form.dataset.submitted = 'true';
  form.querySelectorAll('button[type=submit], input[type=submit]').forEach((button) => {
    button.disabled = true;
  });
});

// <button data-confirm="Cancel this reservation?">: ask in the page's own confirmation box
// (#confirm-dialog in base.html) before submitting its form. Never use the browser's
// window.confirm/alert/prompt or window.open: Chrome can block them for a site, and they
// look like they come from the browser, not from CARE (core/test_ui_rules.py fails on them).
document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-confirm]');
  if (!button) return;
  if (button.dataset.confirmed === 'true') {  // second click, after "Confirm" (buttons outside a form)
    delete button.dataset.confirmed;
    return;
  }
  const dialog = document.getElementById('confirm-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') return;  // very old browser: no box, the server still checks every rule
  event.preventDefault();

  dialog.querySelector('[data-confirm-message]').textContent = button.dataset.confirm;
  const ok = dialog.querySelector('[data-confirm-ok]');
  ok.textContent = button.textContent.trim() || 'Confirm';  // the action itself, e.g. "Publish cruise"
  ok.classList.toggle('danger', button.classList.contains('danger'));
  dialog.returnValue = '';
  dialog.addEventListener('close', () => {
    if (dialog.returnValue !== 'ok') {  // Cancel or Escape
      button.focus();
      return;
    }
    if (button.form) {
      button.form.requestSubmit(button);  // sends the button's name/value; data-submit-once still applies
    } else {
      button.dataset.confirmed = 'true';
      button.click();
    }
  }, { once: true });
  dialog.showModal();  // focus starts on Cancel, the safe choice
});
