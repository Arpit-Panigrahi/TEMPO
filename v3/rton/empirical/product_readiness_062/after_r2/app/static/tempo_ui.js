/**
 * TEMPO Shared UI, Accessibility, Focus & Coordinate Utilities (Phase 10R).
 * Compatible with both Browser (<script src="/static/tempo_ui.js">) and Node.js functional tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoUI = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function formatTimestampClock(sec) {
    if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '--:--';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function clampFrameIndex(frameIdx, totalFrames) {
    const total = Math.max(0, Number(totalFrames) || 0);
    if (total === 0) return 0;
    const raw = Number(frameIdx);
    if (!Number.isFinite(raw)) return 0;
    return Math.max(0, Math.min(total - 1, Math.round(raw)));
  }

  function isEditableElement(el) {
    if (!el || !el.tagName) return false;
    const tag = String(el.tagName).toUpperCase();
    return tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || Boolean(el.isContentEditable);
  }

  /**
   * Computes aspect-ratio-preserving coordinate transforms between FIFA meters and canvas pixels.
   */
  function computePitchTransform(canvasWidth, canvasHeight, pitchDims, paddingPx) {
    const W = Math.max(1, Number(canvasWidth) || 1200);
    const H = Math.max(1, Number(canvasHeight) || 750);
    const L = (pitchDims && typeof pitchDims.length === 'number' && pitchDims.length > 0) ? pitchDims.length : 105.0;
    const PW = (pitchDims && typeof pitchDims.width === 'number' && pitchDims.width > 0) ? pitchDims.width : 68.0;
    const pad = typeof paddingPx === 'number' && paddingPx >= 0 ? paddingPx : 28;
    const availW = Math.max(1, W - pad * 2);
    const availH = Math.max(1, H - pad * 2);
    const scale = Math.min(availW / L, availH / PW);
    const fw = L * scale;
    const fh = PW * scale;
    const padX = (W - fw) / 2;
    const padY = (H - fh) / 2;

    return {
      W,
      H,
      padX,
      padY,
      fw,
      fh,
      pitchLength: L,
      pitchWidth: PW,
      toX: (xm) => padX + (xm / L) * fw,
      toY: (ym) => padY + ((PW - ym) / PW) * fh,
      fromX: (px) => Math.max(0, Math.min(L, ((px - padX) / fw) * L)),
      fromY: (py) => Math.max(0, Math.min(PW, PW - ((py - padY) / fh) * PW)),
    };
  }

  function createAbortControllerSlot() {
    let current = null;
    return {
      next() {
        if (current) {
          try { current.abort(); } catch (_e) {}
        }
        current = typeof AbortController === 'function' ? new AbortController() : null;
        return current ? current.signal : undefined;
      },
      abort() {
        if (current) {
          try { current.abort(); } catch (_e) {}
          current = null;
        }
      },
    };
  }

  function initFocusTrap(container, onClose) {
    if (!container) return () => {};
    let returnFocusTo = null;

    function getFocusable() {
      const sel = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
      return [...container.querySelectorAll(sel)].filter(el => el.offsetParent !== null || container.classList.contains('open'));
    }

    function onKeyDown(e) {
      if (!container.classList.contains('open')) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        if (typeof onClose === 'function') onClose();
        return;
      }
      if (e.key === 'Tab') {
        const items = getFocusable();
        if (items.length === 0) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    }

    document.addEventListener('keydown', onKeyDown);
    return {
      onOpen() {
        returnFocusTo = document.activeElement;
        const items = getFocusable();
        if (items.length > 0) items[0].focus();
      },
      onClose() {
        if (returnFocusTo && typeof returnFocusTo.focus === 'function') {
          returnFocusTo.focus();
          returnFocusTo = null;
        }
      },
      destroy() {
        document.removeEventListener('keydown', onKeyDown);
      },
    };
  }

  function initSidebarNavigation() {
    if (typeof document === 'undefined') return;
    const sidebar = document.getElementById('sidebar');
    const mobileBtn = document.getElementById('mobileMenuBtn');
    const backdrop = document.getElementById('sidebarBackdrop');
    if (!sidebar) return;

    function setOpen(open) {
      sidebar.classList.toggle('open', open);
      if (backdrop) backdrop.classList.toggle('open', open);
      if (mobileBtn) mobileBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (!open && mobileBtn && document.activeElement && sidebar.contains(document.activeElement)) {
        mobileBtn.focus();
      }
    }

    if (mobileBtn) {
      mobileBtn.setAttribute('aria-controls', 'sidebar');
      mobileBtn.setAttribute('aria-expanded', 'false');
      mobileBtn.addEventListener('click', () => setOpen(!sidebar.classList.contains('open')));
    }
    if (backdrop) {
      backdrop.addEventListener('click', () => setOpen(false));
    }
    sidebar.querySelectorAll('.side-link').forEach(link => {
      link.addEventListener('click', () => {
        if (window.innerWidth <= 900) setOpen(false);
      });
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && sidebar.classList.contains('open')) setOpen(false);
    });
  }

  return {
    formatTimestampClock,
    clampFrameIndex,
    isEditableElement,
    computePitchTransform,
    createAbortControllerSlot,
    initFocusTrap,
    initSidebarNavigation,
  };
}));
