// Only starts the app. The screens import from the app's own file, never from this one: the page asks for this one with
// ?v=, and a second address for the same module would run the whole app twice (same as public-live-entry.js).
import('./main.jsx');
