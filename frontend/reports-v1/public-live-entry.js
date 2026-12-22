// Only starts the screen. The 3D chunk imports from the screen's own chunk, never from this file: the page asks for this
// one with ?v=, and a second address for the same module would run everything twice.
import('./PublicLive.jsx').then(({mount}) => mount(document.getElementById('supertag-public-live')));
