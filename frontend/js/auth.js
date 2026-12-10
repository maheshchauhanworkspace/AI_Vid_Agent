/* ═══════════════════════════════════════════════════════════════
   AUTH.JS — Clerk initialization, sign-in gate, session tokens
   ═══════════════════════════════════════════════════════════════ */

const ClerkAuth = (() => {
  /* Clerk Core 3: the UI bundle and the SDK come from the instance itself. */
  const UI_SCRIPT_PATH = '/npm/@clerk/ui@1/dist/ui.browser.js';
  const SDK_SCRIPT_PATH = '/npm/@clerk/clerk-js@6/dist/clerk.browser.js';

  let clerk = null;
  let currentUser = null;
  let mountedMode = null; // 'signIn' | 'signUp' | null
  let mountedEl = null;
  let readyPromise = null;

  /* Dark glass theme for the Clerk form. Public keys only — no secrets. */
  const CLERK_APPEARANCE = {
    elements: {
      // Our glass card is the only card — no inner panel.
      card: 'bg-transparent shadow-none border-0',
      rootBox: 'w-full',
    },
    variables: {
      colorPrimary: '#00F5FF',
      colorBackground: 'transparent',
      colorText: '#FFFFFF',
      colorTextSecondary: 'rgba(255,255,255,0.62)',
      colorInputBackground: 'rgba(255,255,255,0.05)',
      colorInputText: '#FFFFFF',
      colorDanger: '#FF4D6A',
      borderRadius: '12px',
      // Keep the form compact, so the whole card fits on a laptop screen.
      spacingUnit: '0.62rem',
      fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Helvetica, Arial, sans-serif",
    },
  };

  /* ── Clerk script loader ───────────────────────────────────── */
  function clerkDomainFromKey(publishableKey) {
    try {
      // pk_test_<base64(host$)> -> host
      return atob(publishableKey.split('_')[2]).slice(0, -1);
    } catch {
      return null;
    }
  }

  function injectScript(url, attributes = {}) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = url;
      script.async = false; // keep the UI bundle before the SDK
      script.crossOrigin = 'anonymous';
      Object.entries(attributes).forEach(([name, value]) => script.setAttribute(name, value));
      script.onload = () => resolve();
      script.onerror = () => reject(new Error(`Could not load ${url}`));
      document.head.appendChild(script);
    });
  }

  async function loadClerkSdk(publishableKey, domain) {
    if (window.Clerk) return window.Clerk;
    if (!domain) throw new Error('Could not read your Clerk domain from the publishable key.');

    await injectScript(`https://${domain}${UI_SCRIPT_PATH}`, { 'data-clerk-ui': 'true' });
    await injectScript(`https://${domain}${SDK_SCRIPT_PATH}`, {
      'data-clerk-sdk': 'true',
      // The key is public. It lets the SDK create its default instance.
      'data-clerk-publishable-key': publishableKey,
    });

    if (!window.Clerk) throw new Error('Clerk did not start after its scripts loaded.');
    return window.Clerk;
  }

  /* ── Gate UI ───────────────────────────────────────────────── */
  function showGate() {
    const gate = document.getElementById('authGate');
    if (gate) gate.hidden = false;
    document.body.classList.add('auth-locked');
  }

  function hideGate() {
    const gate = document.getElementById('authGate');
    if (gate) gate.hidden = true;
    document.body.classList.remove('auth-locked');
  }

  function setGateMessage(text, isError = true) {
    const el = document.getElementById('authGateMessage');
    if (!el) return;
    el.textContent = text || '';
    el.hidden = !text;
    el.classList.toggle('is-error', Boolean(isError));
  }

  /* Remove the open Clerk form the supported way, so React can clean up. */
  function unmountCurrent() {
    if (!clerk || !mountedEl) return;
    try {
      if (mountedMode === 'signUp' && typeof clerk.unmountSignUp === 'function') {
        clerk.unmountSignUp(mountedEl);
      } else if (typeof clerk.unmountSignIn === 'function') {
        clerk.unmountSignIn(mountedEl);
      }
    } catch (err) {
      console.warn('Clerk unmount failed:', err);
    }
    mountedEl = null;
    mountedMode = null;
  }

  /* Mount Clerk's sign-in or sign-up form inside our own card. */
  function mountForm(mode = 'signIn') {
    const host = document.getElementById('clerkMount');
    if (!host || !clerk) return;
    if (mountedMode === mode && mountedEl) return;

    unmountCurrent();
    host.innerHTML = '';

    const node = document.createElement('div');
    node.className = 'clerk-mount-node';
    host.appendChild(node);

    try {
      if (mode === 'signUp') {
        clerk.mountSignUp(node, { appearance: CLERK_APPEARANCE });
      } else {
        clerk.mountSignIn(node, { appearance: CLERK_APPEARANCE });
      }
      mountedMode = mode;
      mountedEl = node;
      syncTabs();
    } catch (err) {
      console.error('Clerk mount failed:', err);
      mountedMode = null;
      mountedEl = null;
      host.innerHTML = '<p class="auth-loading">Could not open the form. Please reload the page.</p>';
    }
  }

  function syncTabs() {
    const signIn = document.getElementById('authTabSignIn');
    const signUp = document.getElementById('authTabSignUp');
    const isSignUp = mountedMode === 'signUp';
    if (signIn) {
      signIn.classList.toggle('is-active', !isSignUp);
      signIn.setAttribute('aria-selected', String(!isSignUp));
    }
    if (signUp) {
      signUp.classList.toggle('is-active', isSignUp);
      signUp.setAttribute('aria-selected', String(isSignUp));
    }
  }

  /* Clerk's own "Sign up" link would leave the page. Keep it in the card. */
  function keepSignUpInCard() {
    const el = document.getElementById('clerkMount');
    if (!el) return;
    el.addEventListener('click', (event) => {
      const link = event.target && event.target.closest ? event.target.closest('a') : null;
      if (!link) return;
      const href = link.getAttribute('href') || '';
      const wantsSignUp = /sign-up/.test(href);
      const wantsSignIn = /sign-in/.test(href);
      if (!wantsSignUp && !wantsSignIn) return;
      event.preventDefault();
      event.stopPropagation();
      mountForm(wantsSignUp ? 'signUp' : 'signIn');
    }, true);
  }

  /* ── Navbar user chip ──────────────────────────────────────── */
  function updateNav(user) {
    const chip = document.getElementById('navUser');
    const name = document.getElementById('navUserName');
    const avatar = document.getElementById('navAvatar');
    const historyBtn = document.getElementById('historyNavBtn');
    const mobileHistory = document.getElementById('historyBtnMobile');
    const mobileSignOut = document.getElementById('signOutBtnMobile');

    if (user) {
      if (chip) chip.hidden = false;
      if (name) name.textContent = displayName(user);
      if (avatar) {
        if (user.imageUrl) {
          avatar.src = user.imageUrl;
          avatar.hidden = false;
        } else {
          avatar.hidden = true;
        }
      }
      if (historyBtn) historyBtn.hidden = false;
      if (mobileHistory) mobileHistory.hidden = false;
      if (mobileSignOut) mobileSignOut.hidden = false;
    } else {
      if (chip) chip.hidden = true;
      if (historyBtn) historyBtn.hidden = true;
      if (mobileHistory) mobileHistory.hidden = true;
      if (mobileSignOut) mobileSignOut.hidden = true;
    }
  }

  function displayName(user) {
    if (!user) return 'Account';
    if (user.fullName) return user.fullName;
    if (user.username) return user.username;
    if (user.primaryEmailAddress && user.primaryEmailAddress.emailAddress) {
      return user.primaryEmailAddress.emailAddress;
    }
    return 'Account';
  }

  /* ── State handling ────────────────────────────────────────── */
  function handleState() {
    const user = (clerk && clerk.user) || null;
    currentUser = user;

    if (user) {
      hideGate();
      updateNav(user);
      mountedMode = null;
      if (typeof window.stopAuthRobot === 'function') window.stopAuthRobot();
      // Touch the profile row so the account exists in MongoDB.
      if (typeof fetchMe === 'function') fetchMe().catch(() => {});
    } else {
      activeHistoryId = null;
      updateNav(null);
      showGate();
      setGateMessage('');
      // Only mount once, so a Clerk event cannot reset the user's chosen tab.
      if (!mountedMode) mountForm('signIn');
    }

    document.dispatchEvent(new CustomEvent('auth:change', { detail: { user } }));
  }

  /* ── Public API ────────────────────────────────────────────── */
  async function init() {
    if (readyPromise) return readyPromise;

    readyPromise = (async () => {
      let config;
      try {
        const res = await fetch('/api/config');
        config = await res.json();
      } catch {
        showGate();
        setGateMessage('Cannot reach the server. Please reload the page.');
        return null;
      }

      if (!config || !config.clerk_publishable_key) {
        showGate();
        setGateMessage('Sign-in is not configured. Set CLERK_PUBLISHABLE_KEY in .env and restart the server.');
        return null;
      }

      try {
        const domain = clerkDomainFromKey(config.clerk_publishable_key) || config.clerk_frontend_api || null;
        clerk = await loadClerkSdk(config.clerk_publishable_key, domain);
        try {
          await clerk.load({ ui: { ClerkUI: window.__internal_ClerkUICtor }, appearance: CLERK_APPEARANCE });
        } catch (loadErr) {
          console.warn('clerk.load with the UI bundle failed, retrying without it:', loadErr);
          await clerk.load({ appearance: CLERK_APPEARANCE });
        }
      } catch (err) {
        console.error('Clerk init failed:', err);
        showGate();
        setGateMessage(err.message || 'Sign-in could not start. Please reload.');
        return null;
      }

      clerk.addListener(() => handleState());
      handleState();
      return clerk;
    })();

    return readyPromise;
  }

  async function getToken(skipCache = false) {
    if (!clerk || !clerk.session) return null;
    try {
      return await clerk.session.getToken(skipCache ? { skipCache: true } : undefined);
    } catch (err) {
      console.warn('Could not get a session token:', err);
      return null;
    }
  }

  async function signOut() {
    try {
      if (clerk) await clerk.signOut();
    } catch (err) {
      console.warn('Sign out failed:', err);
    }
    sessionStorage.removeItem('session_id');
    window.location.reload();
  }

  function onUnauthorized() {
    if (!clerk) return;
    showGate();
    setGateMessage('Your session ended. Please sign in again.', false);
    // Reload once so every cached view is discarded.
    setTimeout(() => window.location.reload(), 800);
  }

  function user() {
    return currentUser;
  }

  function setMode(mode) {
    mountForm(mode === 'signUp' ? 'signUp' : 'signIn');
  }

  return { init, getToken, signOut, onUnauthorized, user, setMode, keepSignUpInCard };
})();

/* ── Wire buttons + start auth ───────────────────────────────── */
document.addEventListener('DOMContentLoaded', () => {
  const signOutBtn = document.getElementById('signOutBtn');
  const signOutMobile = document.getElementById('signOutBtnMobile');
  if (signOutBtn) signOutBtn.addEventListener('click', () => ClerkAuth.signOut());
  if (signOutMobile) signOutMobile.addEventListener('click', () => ClerkAuth.signOut());

  const tabSignIn = document.getElementById('authTabSignIn');
  const tabSignUp = document.getElementById('authTabSignUp');
  if (tabSignIn) tabSignIn.addEventListener('click', () => ClerkAuth.setMode('signIn'));
  if (tabSignUp) tabSignUp.addEventListener('click', () => ClerkAuth.setMode('signUp'));
  if (typeof ClerkAuth.keepSignUpInCard === 'function') ClerkAuth.keepSignUpInCard();

  // The app is behind auth, so show the gate until Clerk confirms a session.
  const gate = document.getElementById('authGate');
  if (gate) gate.hidden = false;
  document.body.classList.add('auth-locked');

  ClerkAuth.init();
});
