/* TEMPO V2 Bounded Chunk Buffer & Abortable API Client (V2-001D-1).
 * Keeps at most MAX_CHUNKS bounded chunks per active match, never bridges across periods,
 * and aborts stale fetches on match/period switch or teardown.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoV2FrameBuffer = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var DEFAULT_CHUNK_SIZE = 200; // Strictly <= 250 API MAX_CHUNK_FRAMES
  var DEFAULT_MAX_CHUNKS = 5;   // <= 1,000 frames resident in browser memory

  function humanizeApiError(status, payload, fallbackMsg) {
    var code = payload && payload.error && payload.error.code;
    if (status === 503 || code === 'source_unavailable_or_invalid' || code === 'match_loading_timeout') {
      return 'Match data is currently unavailable on disk or still loading. Please wait a moment and try again.';
    }
    if (status === 404 || code === 'match_not_found' || code === 'period_not_found') {
      return 'The selected match or half could not be found.';
    }
    if (status >= 500) {
      return 'The local data server reported an error while reading match frames. Please retry.';
    }
    return fallbackMsg || 'Could not load match data from the local server.';
  }

  function createFrameBuffer(options) {
    var opts = options || {};
    var fetchImpl = opts.fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
    var baseUrl = opts.baseUrl || '';
    var chunkSize = Math.min(250, Math.max(10, Number(opts.chunkSize) || DEFAULT_CHUNK_SIZE));
    var maxChunks = Math.max(2, Number(opts.maxChunks) || DEFAULT_MAX_CHUNKS);

    var generation = 0;
    var activeMatchId = null;
    var activePeriod = null;
    var activeSnapshot = null;
    var chunks = new Map();       // key: `${period}:${chunkStart}` -> { start, endIncl, frames: Frame[] }
    var frameByIndex = new Map(); // canonical index -> Frame (strictly owned by active chunks)
    var pendingSeed = null;       // single transient frame during jump fetch; cleared on chunk store/evict
    var inFlight = new Map();     // key -> Promise
    var controllers = new Set();  // Active AbortControllers
    var maxTotalFrames = maxChunks * chunkSize;

    function cancelPending() {
      generation += 1;
      controllers.forEach(function (ctrl) {
        try { ctrl.abort(); } catch (_e) {}
      });
      controllers.clear();
      inFlight.clear();
    }

    function clearCache() {
      cancelPending();
      chunks.clear();
      frameByIndex.clear();
      pendingSeed = null;
    }

    function setMatchPeriod(matchId, period, snapshot) {
      if (matchId !== activeMatchId || (snapshot !== undefined && snapshot !== activeSnapshot)) {
        activeSnapshot = snapshot;
        clearCache();
        activeMatchId = matchId;
        activePeriod = period;
        return;
      }
      if (period !== activePeriod) {
        cancelPending();
        pendingSeed = null;
        activePeriod = period;
      }
    }

    function alignChunkStart(index, periodInfo) {
      var pFirst = periodInfo.first_index;
      var offset = Math.max(0, Math.floor((index - pFirst) / chunkSize) * chunkSize);
      return pFirst + offset;
    }

    function evictIfNeeded(protectedKey) {
      var seedReserve = (pendingSeed && pendingSeed.frame && !frameByIndex.has(pendingSeed.frame.index)) ? 1 : 0;
      while (chunks.size > maxChunks || (frameByIndex.size + seedReserve) > maxTotalFrames) {
        var oldestKey = chunks.keys().next().value;
        if (!oldestKey) break;
        if (oldestKey === protectedKey && chunks.size > 1) {
          var val = chunks.get(oldestKey);
          chunks.delete(oldestKey);
          chunks.set(oldestKey, val);
          oldestKey = chunks.keys().next().value;
        }
        var entry = chunks.get(oldestKey);
        chunks.delete(oldestKey);
        if (entry && Array.isArray(entry.frames)) {
          for (var i = 0; i < entry.frames.length; i++) {
            var fr = entry.frames[i];
            if (fr && typeof fr.index === 'number') {
              frameByIndex.delete(fr.index);
            }
          }
        }
        if (chunks.size <= maxChunks && (frameByIndex.size + seedReserve) <= maxTotalFrames) {
          break;
        }
      }
      if ((frameByIndex.size + seedReserve) > maxTotalFrames) {
        pendingSeed = null;
      }
    }

    async function fetchJsonWithSignal(path, externalSignal) {
      if (!fetchImpl) throw new Error('Fetch API unavailable');
      if (externalSignal && externalSignal.aborted) {
        var preAborted = new Error('Request aborted');
        preAborted.name = 'AbortError';
        throw preAborted;
      }
      var res = await fetchImpl(baseUrl + path, {
        cache: 'no-store',
        signal: externalSignal || undefined,
      });
      if (externalSignal && externalSignal.aborted) {
        var midAborted = new Error('Request aborted');
        midAborted.name = 'AbortError';
        throw midAborted;
      }
      var data = null;
      try { data = await res.json(); } catch (_e) { data = null; }
      if (externalSignal && externalSignal.aborted) {
        var postAborted = new Error('Request aborted');
        postAborted.name = 'AbortError';
        throw postAborted;
      }
      if (!res.ok) {
        var err = new Error(humanizeApiError(res.status, data));
        err.status = res.status;
        err.payload = data;
        throw err;
      }
      return data;
    }

    async function fetchJson(path, localGen) {
      if (!fetchImpl) throw new Error('Fetch API unavailable');
      var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
      if (ctrl) controllers.add(ctrl);
      try {
        var data = await fetchJsonWithSignal(path, ctrl ? ctrl.signal : null);
        if (localGen !== generation) {
          var cancelled = new Error('Request superseded');
          cancelled.name = 'AbortError';
          throw cancelled;
        }
        return data;
      } finally {
        if (ctrl) controllers.delete(ctrl);
      }
    }

    async function stageFrame(matchId, periodInfo, index, externalSignal, snapshot) {
      if (!matchId || !periodInfo) {
        throw new Error('Match or half period information is missing.');
      }
      var pNum = periodInfo.period;
      var expectedSnapshot = snapshot === undefined ? (matchId === activeMatchId ? activeSnapshot : null) : snapshot;
      var clamped = Math.max(periodInfo.first_index, Math.min(periodInfo.last_index, Math.round(index)));

      // Fast path ONLY when requested match & period match the currently committed cache
      if (matchId === activeMatchId && expectedSnapshot === activeSnapshot && pNum === activePeriod && frameByIndex.has(clamped)) {
        var cached = frameByIndex.get(clamped);
        if (cached && cached.period === pNum && cached.index === clamped && (!cached.match_id || cached.match_id === matchId)) {
          return { ok: true, frame: cached, record: null, hitCache: true };
        }
      }

      var chunkStart = alignChunkStart(clamped, periodInfo);
      if (chunkStart < periodInfo.first_index || chunkStart > periodInfo.last_index) {
        throw new Error('Requested frame is outside half bounds.');
      }
      var count = Math.min(chunkSize, periodInfo.last_index - chunkStart + 1);
      var key = pNum + ':' + chunkStart;
      var payload = await fetchJsonWithSignal(
        '/api/v2/matches/' + encodeURIComponent(matchId) +
        '/frames?start=' + encodeURIComponent(chunkStart) +
        '&count=' + encodeURIComponent(count) + (expectedSnapshot ? '&snapshot_id=' + encodeURIComponent(expectedSnapshot) : ''),
        externalSignal
      );
      if (expectedSnapshot && (!payload || payload.snapshot_id !== expectedSnapshot || (payload.frames || []).some(function(f){return f.snapshot_id !== expectedSnapshot;}))) {
        var mismatch = new Error('Frame snapshot does not match metadata.'); mismatch.status = 409; throw mismatch;
      }
      var frames = payload && Array.isArray(payload.frames) ? payload.frames : [];
      var targetFrame = null;
      for (var i = 0; i < frames.length; i++) {
        var fr = frames[i];
        if (fr && fr.index === clamped && fr.period === pNum && (!fr.match_id || fr.match_id === matchId)) {
          targetFrame = fr;
          break;
        }
      }
      if (!targetFrame) {
        throw new Error('Loaded frame response did not contain the requested frame.');
      }
      return {
        ok: true,
        frame: targetFrame,
        record: {
          key: key,
          start: chunkStart,
          endIncl: chunkStart + Math.max(0, frames.length - 1),
          frames: frames,
        },
        hitCache: false,
      };
    }

    function commitFrameResult(matchId, periodNum, stageResult) {
      setMatchPeriod(matchId, periodNum, stageResult && stageResult.frame && stageResult.frame.snapshot_id);
      if (stageResult && stageResult.record) {
        var record = stageResult.record;
        if (chunks.has(record.key)) {
          chunks.delete(record.key);
        }
        chunks.set(record.key, record);
        for (var i = 0; i < record.frames.length; i++) {
          var fr = record.frames[i];
          if (fr && fr.period === periodNum && typeof fr.index === 'number') {
            frameByIndex.set(fr.index, fr);
          }
        }
        if (pendingSeed && pendingSeed.matchId === matchId && pendingSeed.periodNum === periodNum && frameByIndex.has(pendingSeed.frame.index)) {
          pendingSeed = null;
        }
        evictIfNeeded(record.key);
      } else if (stageResult && stageResult.frame && stageResult.hitCache) {
        var cIdx = stageResult.frame.index;
        for (var k of chunks.keys()) {
          if (k.indexOf(periodNum + ':') === 0) {
            var ch = chunks.get(k);
            if (ch && cIdx >= ch.start && cIdx <= ch.endIncl) {
              chunks.delete(k);
              chunks.set(k, ch);
              break;
            }
          }
        }
      }
      if (stageResult && stageResult.frame) {
        return getCachedFrame(stageResult.frame.index, periodNum) || stageResult.frame;
      }
      return null;
    }

    async function fetchChunk(matchId, periodInfo, chunkStart) {
      var pNum = periodInfo.period;
      var pLast = periodInfo.last_index;
      if (chunkStart < periodInfo.first_index || chunkStart > pLast) return null;
      var key = pNum + ':' + chunkStart;

      if (chunks.has(key)) {
        // Touch LRU
        var existing = chunks.get(key);
        chunks.delete(key);
        chunks.set(key, existing);
        return existing;
      }
      if (inFlight.has(key)) {
        return inFlight.get(key);
      }

      var count = Math.min(chunkSize, pLast - chunkStart + 1);
      var localGen = generation;
      var promise = (async function () {
        try {
          var payload = await fetchJson(
            '/api/v2/matches/' + encodeURIComponent(matchId) +
            '/frames?start=' + encodeURIComponent(chunkStart) +
            '&count=' + encodeURIComponent(count) + (activeSnapshot ? '&snapshot_id=' + encodeURIComponent(activeSnapshot) : ''),
            localGen
          );
          if (localGen !== generation || matchId !== activeMatchId || pNum !== activePeriod) {
            return null;
          }
          if (activeSnapshot && (payload.snapshot_id !== activeSnapshot || (payload.frames || []).some(function(f){return f.snapshot_id !== activeSnapshot;}))) throw new Error('Snapshot mismatch');
          var frames = Array.isArray(payload.frames) ? payload.frames : [];
          var record = {
            start: chunkStart,
            endIncl: chunkStart + Math.max(0, frames.length - 1),
            frames: frames,
          };
          chunks.set(key, record);
          for (var i = 0; i < frames.length; i++) {
            var fr = frames[i];
            if (fr && fr.period === pNum && typeof fr.index === 'number') {
              frameByIndex.set(fr.index, fr);
            }
          }
          if (pendingSeed && pendingSeed.matchId === matchId && pendingSeed.periodNum === pNum && frameByIndex.has(pendingSeed.frame.index)) {
            pendingSeed = null;
          }
          evictIfNeeded(key);
          return record;
        } finally {
          inFlight.delete(key);
        }
      })();

      inFlight.set(key, promise);
      return promise;
    }

    async function ensureFrame(matchId, periodInfo, index) {
      setMatchPeriod(matchId, periodInfo.period);
      var clamped = Math.max(periodInfo.first_index, Math.min(periodInfo.last_index, Math.round(index)));
      if (frameByIndex.has(clamped)) {
        var cached = frameByIndex.get(clamped);
        if (cached && cached.period === periodInfo.period) {
          var hitKey = periodInfo.period + ':' + alignChunkStart(clamped, periodInfo);
          if (chunks.has(hitKey)) {
            var cObj = chunks.get(hitKey);
            chunks.delete(hitKey);
            chunks.set(hitKey, cObj);
          }
          return cached;
        }
      }
      var chunkStart = alignChunkStart(clamped, periodInfo);
      await fetchChunk(matchId, periodInfo, chunkStart);
      return frameByIndex.get(clamped) || null;
    }

    function maybePrefetchNext(matchId, periodInfo, currentIndex) {
      if (matchId !== activeMatchId || periodInfo.period !== activePeriod) return;
      var currentStart = alignChunkStart(currentIndex, periodInfo);
      var nextStart = currentStart + chunkSize;
      if (nextStart > periodInfo.last_index) return;
      // Trigger single ahead-chunk prefetch only in the final 40% of the current chunk
      if ((currentIndex - currentStart) < Math.floor(chunkSize * 0.6)) return;
      var nextKey = periodInfo.period + ':' + nextStart;
      if (chunks.has(nextKey) || inFlight.has(nextKey)) return;
      // Only keep at most 1 prefetch active at a time
      if (inFlight.size > 0) return;
      fetchChunk(matchId, periodInfo, nextStart).catch(function () {});
    }

    function getCachedFrame(index, periodNum) {
      var fr = frameByIndex.get(index);
      if (!fr && pendingSeed && pendingSeed.matchId === activeMatchId && pendingSeed.periodNum === activePeriod && pendingSeed.frame && pendingSeed.frame.index === index) {
        fr = pendingSeed.frame;
      }
      if (!fr || (typeof periodNum === 'number' && fr.period !== periodNum)) return null;
      return fr;
    }

    function seedFrame(matchId, periodNum, frame) {
      if (matchId !== activeMatchId || periodNum !== activePeriod) return;
      if (!frame || frame.period !== periodNum || typeof frame.index !== 'number') return;
      if (frameByIndex.has(frame.index)) return;
      pendingSeed = { matchId: matchId, periodNum: periodNum, frame: frame };
      evictIfNeeded(null);
    }

    function stats() {
      var extraSeed = (pendingSeed && pendingSeed.frame && !frameByIndex.has(pendingSeed.frame.index)) ? 1 : 0;
      return {
        generation: generation,
        activeMatchId: activeMatchId,
        activePeriod: activePeriod,
        chunkCount: chunks.size,
        frameCount: frameByIndex.size + extraSeed,
        inFlightCount: inFlight.size,
      };
    }

    return {
      fetchJson: function (path) { return fetchJson(path, generation); },
      fetchJsonWithSignal: fetchJsonWithSignal,
      stageFrame: stageFrame,
      commitFrameResult: commitFrameResult,
      setMatchPeriod: setMatchPeriod,
      ensureFrame: ensureFrame,
      maybePrefetchNext: maybePrefetchNext,
      getCachedFrame: getCachedFrame,
      seedFrame: seedFrame,
      cancelPending: cancelPending,
      clearCache: clearCache,
      stats: stats,
      chunkSize: chunkSize,
      maxChunks: maxChunks,
    };
  }

  return {
    createFrameBuffer: createFrameBuffer,
    humanizeApiError: humanizeApiError,
  };
}));
