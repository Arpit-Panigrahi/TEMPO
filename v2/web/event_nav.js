/* TEMPO V2 Factual Event Navigation & Timeline Markers (V2-001D-2).
 * Purely factual event taxonomy, deduplication with conflict rejection, deterministic
 * same-period frame clustering, bounded chunked loading, and XSS-safe plain formatting.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TempoV2EventNav = factory();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var EVENT_PAGE_SIZE = 200; // Matches API MAX_EVENTS_PAGE
  var DEFAULT_VISIBLE_ROWS = 50;
  var DEFAULT_TIMELINE_BINS = 50;

  var CATEGORY_META = {
    pass: { key: 'pass', label: 'Passes & crosses' },
    shot: { key: 'shot', label: 'Shots' },
    set_piece: { key: 'set_piece', label: 'Set pieces & restarts' },
    challenge_foul: { key: 'challenge_foul', label: 'Challenges, fouls & cards' },
    possession_ball: { key: 'possession_ball', label: 'Recoveries & ball actions' },
    match_admin: { key: 'match_admin', label: 'Substitutions & match records' },
    other: { key: 'other', label: 'Other recorded events' },
  };

  var EXACT_TYPE_MAP = {
    'PASS': { label: 'Pass', cat: 'pass' },
    'PASS:HEAD': { label: 'Headed pass', cat: 'pass' },
    'PASS:GOAL KICK': { label: 'Goal kick pass', cat: 'set_piece' },
    'PASS:CROSS': { label: 'Cross', cat: 'pass' },
    'PASS:DEEP BALL': { label: 'Deep ball pass', cat: 'pass' },
    'PASS:HEAD-CLEARANCE': { label: 'Headed clearance pass', cat: 'pass' },
    'PASS:THROUGH BALL-DEEP BALL': { label: 'Through ball', cat: 'pass' },
    'PASS:CLEARANCE': { label: 'Clearance pass', cat: 'pass' },
    'Play/Pass': { label: 'Pass', cat: 'pass' },
    'Play/Cross': { label: 'Cross', cat: 'pass' },
    'OtherBallAction': { label: 'Ball action', cat: 'possession_ball' },
    'BallClaiming': { label: 'Ball claimed', cat: 'possession_ball' },
    'BallDeflection': { label: 'Ball deflection', cat: 'possession_ball' },
    'TacklingGame': { label: 'Challenge / duel', cat: 'challenge_foul' },
    'Foul': { label: 'Foul', cat: 'challenge_foul' },
    'FAULT RECEIVED': { label: 'Foul received', cat: 'challenge_foul' },
    'Caution': { label: 'Yellow card (caution)', cat: 'challenge_foul' },
    'CARD:YELLOW': { label: 'Yellow card', cat: 'challenge_foul' },
    'PlayerNotSentOff': { label: 'Disciplinary review (not sent off)', cat: 'challenge_foul' },
    'Delete': { label: 'Deleted source record', cat: 'match_admin' },
    'ThrowIn/Play': { label: 'Throw-in', cat: 'set_piece' },
    'SET PIECE:THROW IN': { label: 'Throw-in', cat: 'set_piece' },
    'FreeKick/Play': { label: 'Free kick', cat: 'set_piece' },
    'SET PIECE:FREE KICK': { label: 'Free kick', cat: 'set_piece' },
    'GoalKick/Play': { label: 'Goal kick', cat: 'set_piece' },
    'CornerKick/Play': { label: 'Corner kick', cat: 'set_piece' },
    'SET PIECE:CORNER KICK': { label: 'Corner kick', cat: 'set_piece' },
    'KickOff/Play': { label: 'Kick-off', cat: 'set_piece' },
    'SET PIECE:KICK OFF': { label: 'Kick-off', cat: 'set_piece' },
    'Offside': { label: 'Offside', cat: 'set_piece' },
    'ShotAtGoal/ShotWide': { label: 'Shot (wide)', cat: 'shot' },
    'ShotAtGoal/SavedShot': { label: 'Shot (saved)', cat: 'shot' },
    'ShotAtGoal/BlockedShot': { label: 'Shot (blocked)', cat: 'shot' },
    'ShotAtGoal/SuccessfulShot': { label: 'Shot (scored)', cat: 'shot' },
    'ShotAtGoal/ShotWoodWork': { label: 'Shot (hit woodwork)', cat: 'shot' },
    'Penalty/ShotAtGoal': { label: 'Penalty shot', cat: 'shot' },
    'GoalDisallowed': { label: 'Goal disallowed', cat: 'shot' },
    'SHOT:ON TARGET-GOAL': { label: 'Shot (on target, goal)', cat: 'shot' },
    'SHOT:HEAD-ON TARGET-GOAL': { label: 'Headed shot (goal)', cat: 'shot' },
    'SHOT:ON TARGET-SAVED': { label: 'Shot (on target, saved)', cat: 'shot' },
    'SHOT:HEAD-ON TARGET-SAVED': { label: 'Headed shot (saved)', cat: 'shot' },
    'SHOT:OFF TARGET-OUT': { label: 'Shot (off target)', cat: 'shot' },
    'SHOT:HEAD-OFF TARGET-OUT': { label: 'Headed shot (off target)', cat: 'shot' },
    'SHOT:OFF TARGET': { label: 'Shot (off target)', cat: 'shot' },
    'SHOT:BLOCKED': { label: 'Shot (blocked)', cat: 'shot' },
    'SHOT:HEAD-WOODWORK-OUT': { label: 'Headed shot (woodwork)', cat: 'shot' },
    'Substitution': { label: 'Substitution', cat: 'match_admin' },
    'FinalWhistle': { label: 'Final whistle', cat: 'match_admin' },
    'VideoAssistantAction': { label: 'Video review action', cat: 'match_admin' },
    'ChanceWithoutShot': { label: 'Chance without shot', cat: 'other' },
    'PenaltyNotAwarded': { label: 'Penalty not awarded', cat: 'set_piece' },
    'RefereeBall': { label: 'Drop ball', cat: 'set_piece' },
    'Run': { label: 'Off-ball run', cat: 'other' },
    'OtherPlayerAction': { label: 'Player action', cat: 'other' },
    'SpectacularPlay': { label: 'Notable play', cat: 'other' },
    'PossessionLossBeforeGoal': { label: 'Possession loss before goal', cat: 'possession_ball' },
    'SitterPrevented': { label: 'Clear chance prevented', cat: 'challenge_foul' },
  };

  function describeEventType(rawType) {
    var s = typeof rawType === 'string' && rawType.trim() ? rawType.trim() : 'unknown';
    if (Object.prototype.hasOwnProperty.call(EXACT_TYPE_MAP, s)) {
      return EXACT_TYPE_MAP[s];
    }
    if (s.indexOf('PASS') === 0 || s.indexOf('Play/') === 0) {
      return { label: s.replace('Play/', '').replace('PASS:', 'Pass: '), cat: 'pass' };
    }
    if (s.indexOf('SHOT') === 0 || s.indexOf('ShotAtGoal') === 0) {
      return { label: s.replace('ShotAtGoal/', 'Shot: ').replace('SHOT:', 'Shot: '), cat: 'shot' };
    }
    if (s.indexOf('CHALLENGE') === 0) {
      return { label: 'Challenge (' + s.slice(10).toLowerCase().replace(/-/g, ' ') + ')', cat: 'challenge_foul' };
    }
    if (s.indexOf('RECOVERY') === 0) {
      return { label: s === 'RECOVERY' ? 'Ball recovery' : ('Recovery (' + s.slice(9).toLowerCase() + ')'), cat: 'possession_ball' };
    }
    if (s.indexOf('BALL LOST') === 0) {
      return { label: s === 'BALL LOST' ? 'Ball lost' : ('Ball lost (' + s.slice(10).toLowerCase().replace(/-/g, ' ') + ')'), cat: 'possession_ball' };
    }
    if (s.indexOf('BALL OUT') === 0) {
      return { label: s === 'BALL OUT' ? 'Ball out of play' : ('Ball out (' + s.slice(9).toLowerCase().replace(/-/g, ' ') + ')'), cat: 'possession_ball' };
    }
    if (s.indexOf('SET PIECE') === 0) {
      return { label: s.slice(10).toLowerCase(), cat: 'set_piece' };
    }
    return { label: s, cat: 'other' };
  }

  function unavailableReason(ev) {
    if (!ev) return 'No matching tracking frame';
    if (ev.anchor_status === 'unsynchronized') {
      return 'No matching tracking frame (outside recording clock)';
    }
    if (ev.event_type === 'Delete') {
      return 'Deleted source record — no tracking jump';
    }
    var reasons = Array.isArray(ev.semantic_reasons) ? ev.semantic_reasons : [];
    if (reasons.indexOf('unresolved_end_zero') !== -1) {
      return 'Incomplete event record — no tracking jump';
    }
    return 'No matching tracking frame';
  }

  function formatHalfWord(period) {
    if (period === 1) return 'First half';
    if (period === 2) return 'Second half';
    return 'Period ' + period;
  }

  function formatHalfClock(sec) {
    if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '--:--';
    var totalSec = Math.floor(sec);
    var mins = Math.floor(totalSec / 60);
    var secs = totalSec % 60;
    return String(mins).padStart(2, '0') + ':' + String(secs).padStart(2, '0');
  }

  /**
   * Deduplicates events strictly by (matchId, event_id).
   * Rejects conflicting duplicates rather than merging silently.
   */
  function mergeEventsStrict(seenMap, matchId, pageEvents) {
    var list = Array.isArray(pageEvents) ? pageEvents : [];
    var added = [];
    for (var i = 0; i < list.length; i++) {
      var ev = list[i];
      if (!ev || !ev.event_id) {
        throw new Error('Encountered event record without event_id');
      }
      var key = String(matchId) + '::' + String(ev.event_id);
      if (seenMap.has(key)) {
        var prev = seenMap.get(key);
        if (
          prev.event_type !== ev.event_type ||
          prev.period !== ev.period ||
          prev.target_index !== ev.target_index ||
          prev.jump_allowed !== ev.jump_allowed ||
          prev.source_timestamp_s !== ev.source_timestamp_s
        ) {
          throw new Error('Conflicting duplicate event record for ' + key);
        }
        continue;
      }
      seenMap.set(key, ev);
      added.push(ev);
    }
    return added;
  }

  /**
   * Clusters resolved events strictly inside [periodInfo.first_index, periodInfo.last_index]
   * into deterministic bins along the scrubber track (<= maxBins DOM markers).
   */
  function clusterTimelineMarkers(events, periodInfo, maxBins, selectedEventId) {
    if (!Array.isArray(events) || !periodInfo) return [];
    var pNum = periodInfo.period;
    var pFirst = periodInfo.first_index;
    var pLast = periodInfo.last_index;
    var span = Math.max(1, pLast - pFirst);
    var binsCount = Math.max(10, Math.min(100, Number(maxBins) || DEFAULT_TIMELINE_BINS));
    var bins = new Array(binsCount);

    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      if (!ev || ev.jump_allowed !== true || ev.period !== pNum) continue;
      if (typeof ev.target_index !== 'number' || !Number.isFinite(ev.target_index)) continue;
      if (ev.target_index < pFirst || ev.target_index > pLast) continue;

      var ratio = (ev.target_index - pFirst) / span;
      var binIdx = Math.min(binsCount - 1, Math.max(0, Math.floor(ratio * binsCount)));
      if (!bins[binIdx]) {
        bins[binIdx] = {
          binIndex: binIdx,
          pct: Number((((binIdx + 0.5) / binsCount) * 100).toFixed(2)),
          count: 0,
          hasSelected: false,
          selectedPct: null,
          sampleLabel: describeEventType(ev.event_type).label,
        };
      }
      bins[binIdx].count += 1;
      if (selectedEventId && ev.event_id === selectedEventId) {
        bins[binIdx].hasSelected = true;
        bins[binIdx].selectedPct = Number((ratio * 100).toFixed(3));
      }
    }

    var out = [];
    for (var b = 0; b < bins.length; b++) {
      if (bins[b]) out.push(bins[b]);
    }
    return out;
  }

  function collectCategories(events) {
    var counts = {};
    for (var i = 0; i < events.length; i++) {
      var info = describeEventType(events[i].event_type);
      counts[info.cat] = (counts[info.cat] || 0) + 1;
    }
    var order = ['pass', 'shot', 'set_piece', 'challenge_foul', 'possession_ball', 'match_admin', 'other'];
    var out = [];
    for (var j = 0; j < order.length; j++) {
      var k = order[j];
      if (counts[k] > 0) {
        out.push({ key: k, label: CATEGORY_META[k].label, count: counts[k] });
      }
    }
    return out;
  }

  function filterEvents(events, opts, teamLabels) {
    var cfg = opts || {};
    var periodFilter = cfg.periodFilter || 'current';
    var activePeriod = cfg.activePeriod;
    var category = cfg.category || 'all';
    var q = (typeof cfg.query === 'string' ? cfg.query : '').trim().toLowerCase();
    var homeName = (teamLabels && teamLabels.home ? teamLabels.home : 'home team').toLowerCase();
    var awayName = (teamLabels && teamLabels.away ? teamLabels.away : 'away team').toLowerCase();

    var out = [];
    for (var i = 0; i < events.length; i++) {
      var ev = events[i];
      if (periodFilter === 'current' && typeof activePeriod === 'number' && ev.period !== activePeriod) {
        continue;
      }
      var desc = describeEventType(ev.event_type);
      if (category !== 'all' && desc.cat !== category) {
        continue;
      }
      if (q) {
        var halfTimeTxt = typeof ev.target_period_elapsed_s === 'number' ? formatHalfClock(ev.target_period_elapsed_s) : '';
        var teamTxt = ev.team_id === 'home' ? homeName : (ev.team_id === 'away' ? awayName : '');
        var shirtTxt = ev.actor_shirt_number ? ('#' + String(ev.actor_shirt_number)) : '';
        var haystack = [
          desc.label,
          ev.event_type,
          ev.event_id,
          teamTxt,
          shirtTxt,
          ev.actor_source_label || '',
          halfTimeTxt,
          ev.jump_allowed ? '' : unavailableReason(ev),
        ].join(' ').toLowerCase();
        if (haystack.indexOf(q) === -1) {
          continue;
        }
      }
      out.push(ev);
    }
    return out;
  }

  function createEventLoader(options) {
    var cfg = options || {};
    var fetchImpl = cfg.fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
    var baseUrl = cfg.baseUrl || '';
    var pageSize = Math.min(200, Math.max(1, Number(cfg.pageSize) || EVENT_PAGE_SIZE));

    var generation = 0;
    var activeMatchId = null;
    var controllers = new Set();
    var seenMap = new Map();
    var events = [];
    var totalMatchEvents = 0;
    var pagesLoaded = 0;
    var loading = false;
    var errorMsg = null;

    function cancel() {
      generation += 1;
      controllers.forEach(function (c) { try { c.abort(); } catch (_e) {} });
      controllers.clear();
      loading = false;
    }

    function resetForMatch(matchId) {
      cancel();
      activeMatchId = matchId;
      seenMap.clear();
      events = [];
      totalMatchEvents = 0;
      pagesLoaded = 0;
      errorMsg = null;
    }

    async function fetchJson(path, localGen) {
      if (!fetchImpl) throw new Error('Fetch API unavailable');
      var ctrl = typeof AbortController === 'function' ? new AbortController() : null;
      if (ctrl) controllers.add(ctrl);
      try {
        var res = await fetchImpl(baseUrl + path, {
          cache: 'no-store',
          signal: ctrl ? ctrl.signal : undefined,
        });
        var data = null;
        try { data = await res.json(); } catch (_e) { data = null; }
        if (!res.ok) {
          var err = new Error('Could not load match events right now. Please try again.');
          err.status = res.status;
          err.payload = data;
          throw err;
        }
        if (localGen !== generation) {
          var ab = new Error('Event load superseded');
          ab.name = 'AbortError';
          throw ab;
        }
        return data;
      } finally {
        if (ctrl) controllers.delete(ctrl);
      }
    }

    async function loadAll(matchId, onProgress) {
      resetForMatch(matchId);
      if (!matchId) return [];
      var localGen = generation;
      loading = true;
      errorMsg = null;
      try {
        var offset = 0;
        while (true) {
          var payload = await fetchJson(
            '/api/v2/matches/' + encodeURIComponent(matchId) +
            '/events?offset=' + encodeURIComponent(offset) +
            '&limit=' + encodeURIComponent(pageSize),
            localGen
          );
          if (localGen !== generation || matchId !== activeMatchId) return events;
          totalMatchEvents = Number(payload.total_match_events) || 0;
          var pageEvents = Array.isArray(payload.events) ? payload.events : [];
          mergeEventsStrict(seenMap, matchId, pageEvents);
          for (var i = 0; i < pageEvents.length; i++) {
            events.push(pageEvents[i]);
          }
          pagesLoaded += 1;
          if (typeof onProgress === 'function') {
            onProgress({ events: events, total: totalMatchEvents, done: false });
          }
          offset += pageEvents.length;
          if (pageEvents.length === 0 || events.length >= (Number(payload.filtered_count) || totalMatchEvents)) {
            break;
          }
        }
        loading = false;
        if (typeof onProgress === 'function') {
          onProgress({ events: events, total: totalMatchEvents, done: true });
        }
        return events;
      } catch (err) {
        if (err && err.name === 'AbortError') return events;
        loading = false;
        errorMsg = (err && err.message) || 'Could not load match events.';
        throw err;
      }
    }

    function cacheStats() {
      var approxBytes = 0;
      for (var i = 0; i < events.length; i += 25) {
        approxBytes += JSON.stringify(events[i]).length * 25;
      }
      return {
        matchId: activeMatchId,
        eventCount: events.length,
        totalMatchEvents: totalMatchEvents,
        pagesLoaded: pagesLoaded,
        loading: loading,
        error: errorMsg,
        approxBytes: approxBytes,
      };
    }

    return {
      loadAll: loadAll,
      cancel: cancel,
      resetForMatch: resetForMatch,
      getEvents: function () { return events; },
      cacheStats: cacheStats,
      fetchJson: function (path) { return fetchJson(path, generation); },
    };
  }

  return {
    EVENT_PAGE_SIZE: EVENT_PAGE_SIZE,
    DEFAULT_VISIBLE_ROWS: DEFAULT_VISIBLE_ROWS,
    DEFAULT_TIMELINE_BINS: DEFAULT_TIMELINE_BINS,
    describeEventType: describeEventType,
    unavailableReason: unavailableReason,
    formatHalfWord: formatHalfWord,
    formatHalfClock: formatHalfClock,
    mergeEventsStrict: mergeEventsStrict,
    clusterTimelineMarkers: clusterTimelineMarkers,
    collectCategories: collectCategories,
    filterEvents: filterEvents,
    createEventLoader: createEventLoader,
  };
}));
