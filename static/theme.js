/* Theme toggle + persistence for Halal Tech Daily.
   Effective theme = stored choice if present, else the device preference.
   A stored choice always wins over the OS (the CSS cascade relies on the
   data-theme attribute set here and by the inline FOUC snippet in each page).

   Storage key: 'htd-theme' → 'light' | 'dark' | (cleared for auto).

   Icon state is driven purely by CSS (:root[data-theme] + prefers-color-scheme)
   so there is no flash; this script only keeps aria state in sync. */
(function () {
  'use strict';

  var KEY = 'htd-theme';
  var root = document.documentElement;
  var mq = window.matchMedia('(prefers-color-scheme: dark)');

  function getStored() {
    try {
      var v = window.localStorage.getItem(KEY);
      return v === 'light' || v === 'dark' ? v : null;
    } catch (e) {
      return null;
    }
  }

  function setStored(v) {
    try {
      window.localStorage.setItem(KEY, v);
    } catch (e) {
      /* private mode / quota exceeded: toggle still works for the session */
    }
  }

  function effective() {
    var s = getStored();
    if (s) return s;
    return mq.matches ? 'dark' : 'light';
  }

  function syncButtons() {
    var buttons = document.querySelectorAll('.theme-toggle');
    var eff = effective();
    var dark = eff === 'dark';
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute('aria-pressed', dark ? 'true' : 'false');
      buttons[i].setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
    }
  }

  function apply() {
    var s = getStored();
    if (s) {
      root.setAttribute('data-theme', s);
    } else {
      root.removeAttribute('data-theme');
    }
    syncButtons();
  }

  function toggle() {
    var next = effective() === 'dark' ? 'light' : 'dark';
    setStored(next);
    apply();
  }

  function init() {
    apply();
    var buttons = document.querySelectorAll('.theme-toggle');
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].addEventListener('click', toggle);
    }
    if (mq.addEventListener) {
      mq.addEventListener('change', apply);
    } else if (mq.addListener) {
      mq.addListener(apply);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();