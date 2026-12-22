// Only starts the app. The screens import from the app's own file, never from this one: the page asks for this one with
// ?v=, and a second address for the same module would run the whole app twice (same as public-live-entry.js).
import('./main.jsx').catch(failure => {
  console.error('Reports did not start:', failure);
  // The circle of the first paint (app_v1.html) would turn forever.
  const waiting = document.querySelector('.rs-boot .rs-page-loading');
  if (!waiting) return;
  waiting.setAttribute('role', 'alert');
  const text = document.createElement('span');
  text.textContent = 'Não foi possível carregar o Reports. Confira a conexão.';
  const again = document.createElement('button');
  again.type = 'button';
  again.className = 'reports-inline-link';
  again.textContent = 'Tentar de novo';
  again.onclick = () => location.reload();
  waiting.replaceChildren(text, again);
});
