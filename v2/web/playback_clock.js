/* TEMPO V2 Source-Timestamp Playback Scheduler (V2-001D-1).
 * Uses actual frame source timestamps (never hardcoded fps assumptions), runs RAF
 * only while actively playing, stops cleanly at half boundaries, and never skips frames.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoV2PlaybackClock = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function createPlaybackClock(opts) {
    var cfg = opts || {};
    var raf = cfg.requestAnimationFrame || (typeof requestAnimationFrame === 'function' ? requestAnimationFrame.bind(globalThis) : null);
    var cancelRaf = cfg.cancelAnimationFrame || (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame.bind(globalThis) : null);
    var nowFn = cfg.now || (typeof performance !== 'undefined' && performance.now ? performance.now.bind(performance) : Date.now);

    var DEFAULT_MAX_LAG_MS = 750;
    var maxLagMs = Number.isFinite(Number(cfg.maxLagMs)) && Number(cfg.maxLagMs) > 0
      ? Number(cfg.maxLagMs)
      : DEFAULT_MAX_LAG_MS;

    var playing = false;
    var speed = 1.0;
    var rafId = null;
    var anchorWallMs = 0;
    var anchorSourceS = 0;
    var stats = {
      rafTicks: 0,
      advancedSteps: 0,
      maxLagS: 0,
      catchupTicks: 0,
    };

    function stopRaf() {
      if (rafId !== null && cancelRaf) {
        cancelRaf(rafId);
      }
      rafId = null;
    }

    function reanchor(sourceTimestampS) {
      var now = nowFn();
      anchorWallMs = now;
      anchorSourceS = Number.isFinite(sourceTimestampS) ? sourceTimestampS : 0;
    }

    function pause(reason) {
      var wasPlaying = playing;
      playing = false;
      stopRaf();
      if (wasPlaying && typeof cfg.onStateChange === 'function') {
        cfg.onStateChange(false, reason || 'paused');
      }
    }

    function stepWithTime(wallNowMs) {
      if (!playing) return;
      stats.rafTicks += 1;
      var curIndex = cfg.getCurrentIndex();
      var periodInfo = cfg.getPeriodInfo();
      if (!periodInfo) {
        pause('no_period');
        return;
      }

      if (curIndex >= periodInfo.last_index) {
        pause('period_end');
        return;
      }

      var curFrame = cfg.getFrame(curIndex);
      if (!curFrame || !Number.isFinite(curFrame.source_timestamp_s)) {
        pause('buffering');
        return;
      }

      var elapsedWallS = Math.max(0, (wallNowMs - anchorWallMs) / 1000.0);
      var targetSourceS = anchorSourceS + elapsedWallS * speed;

      var candidate = cfg.getFrame(curIndex + 1);
      if (!candidate || !Number.isFinite(candidate.source_timestamp_s)) {
        pause('buffering');
        return;
      }

      if (candidate.source_timestamp_s <= targetSourceS + 1e-6) {
        // Advance strictly 1 source frame per RAF tick: zero silent frame skipping, zero hidden multi-draw.
        var lagSourceS = Math.max(0, targetSourceS - candidate.source_timestamp_s);
        if (lagSourceS > stats.maxLagS) {
          stats.maxLagS = lagSourceS;
        }
        var lagWallMs = (lagSourceS / Math.max(0.1, speed)) * 1000.0;
        if (lagWallMs > maxLagMs) {
          pause('lag_behind');
          return;
        }
        var nextIdx = curIndex + 1;
        var nextAfter = (nextIdx + 1 <= periodInfo.last_index) ? cfg.getFrame(nextIdx + 1) : null;
        if (nextAfter && Number.isFinite(nextAfter.source_timestamp_s) && nextAfter.source_timestamp_s <= targetSourceS + 1e-6) {
          stats.catchupTicks += 1;
        }
        stats.advancedSteps += 1;
        if (typeof cfg.onAdvance === 'function') {
          cfg.onAdvance(nextIdx);
        }
        if (nextIdx >= periodInfo.last_index) {
          pause('period_end');
          return;
        }
        if (!nextAfter || !Number.isFinite(nextAfter.source_timestamp_s)) {
          pause('buffering');
          return;
        }
      }

      if (playing && raf) {
        rafId = raf(stepWithTime);
      }
    }

    function play() {
      var periodInfo = cfg.getPeriodInfo();
      var curIndex = cfg.getCurrentIndex();
      var curFrame = cfg.getFrame(curIndex);
      if (!periodInfo || !curFrame || !Number.isFinite(curFrame.source_timestamp_s)) {
        return false;
      }
      if (curIndex >= periodInfo.last_index) {
        return false;
      }
      playing = true;
      reanchor(curFrame.source_timestamp_s);
      if (typeof cfg.onStateChange === 'function') {
        cfg.onStateChange(true, 'playing');
      }
      stopRaf();
      if (raf) {
        rafId = raf(stepWithTime);
      }
      return true;
    }

    function setSpeed(nextSpeed) {
      var parsed = Number(nextSpeed);
      if (!Number.isFinite(parsed) || parsed <= 0) return speed;
      speed = parsed;
      if (playing) {
        var curFrame = cfg.getFrame(cfg.getCurrentIndex());
        if (curFrame && Number.isFinite(curFrame.source_timestamp_s)) {
          reanchor(curFrame.source_timestamp_s);
        }
      }
      return speed;
    }

    function isPlaying() { return playing; }
    function getSpeed() { return speed; }
    function destroy() { pause('destroyed'); }

    function getStats() {
      return {
        rafTicks: stats.rafTicks,
        advancedSteps: stats.advancedSteps,
        maxLagS: stats.maxLagS,
        catchupTicks: stats.catchupTicks,
      };
    }

    return {
      play: play,
      pause: pause,
      setSpeed: setSpeed,
      isPlaying: isPlaying,
      getSpeed: getSpeed,
      getStats: getStats,
      reanchor: reanchor,
      stepWithTime: stepWithTime,
      destroy: destroy,
    };
  }

  return {
    createPlaybackClock: createPlaybackClock,
  };
}));
