// CARE Cruise Line: small shared behaviours for every page (docs/07_UI_STYLE_GUIDE.md).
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

// <button data-confirm="Cancel this reservation?">: ask before submitting its form.
document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-confirm]');
  if (button && !window.confirm(button.dataset.confirm)) event.preventDefault();
});
