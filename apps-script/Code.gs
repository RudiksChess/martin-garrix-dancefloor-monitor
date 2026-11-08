/** Private Google Apps Script monitor. See README.md for deployment and verification. */
const CONFIG = Object.freeze({
  eventId: 8542,
  sectionId: 51668,
  sectionName: 'DANCEFLOOR',
  eventUrl: 'https://www.eticket.gt/paso1a.aspx?idevento=8542',
  authUrl: 'https://www.eticket.gt/webRequests/Access/Auth.ashx?action=getGuestToken',
  sectionsUrl: 'https://api.eticket.com.gt/v2/sections/event/8542',
  endAt: '2026-11-14T02:00:00Z',
  recipients: ['rompich.rudik@gmail.com', 'darlingnanin@gmail.com'],
  stateKey: 'DANCEFLOOR_MONITOR_V1',
  handler: 'runCheck'
});

function initialState() {
  return {
    schema_version: 1, event_id: CONFIG.eventId,
    last_known_status: null, episode_id: null, sent_recipients: [],
    latest: null, last_delivery_error: null
  };
}

function loadState() {
  let state;
  try {
    const raw = PropertiesService.getScriptProperties().getProperty(CONFIG.stateKey);
    state = raw ? JSON.parse(raw) : initialState();
  } catch (_) {
    throw new Error('The saved monitor checkpoint could not be read.');
  }
  if (!state || state.schema_version !== 1 || state.event_id !== CONFIG.eventId ||
      !Array.isArray(state.sent_recipients) ||
      !state.sent_recipients.every(value => CONFIG.recipients.includes(value)) ||
      ![null, 'available', 'sold_out'].includes(state.last_known_status) ||
      (state.episode_id !== null && typeof state.episode_id !== 'string')) {
    throw new Error('The saved monitor checkpoint is invalid; review is required.');
  }
  return state;
}

function saveState(state) {
  try {
    PropertiesService.getScriptProperties().setProperty(CONFIG.stateKey, JSON.stringify(state));
  } catch (_) {
    throw new Error('The monitor checkpoint could not be persisted.');
  }
}

function snapshot(status, reason, now, sections) {
  return {
    schema_version: 1, event_id: CONFIG.eventId, event_name: 'MARTIN GARRIX',
    url: CONFIG.eventUrl, target_section: CONFIG.sectionName,
    checked_at: now.toISOString(), status: status,
    sections: sections || [], reason: reason
  };
}

function classifySections(payload, now) {
  if (!Array.isArray(payload) || payload.length === 0 || payload.some(section =>
      !section || typeof section !== 'object' || Array.isArray(section) ||
      typeof section.name !== 'string' || !Number.isInteger(section.sectionID))) {
    return snapshot('unknown', 'The availability response contained malformed section records.', now);
  }
  const candidates = payload.filter(section =>
    section.name.trim().toUpperCase() === CONFIG.sectionName || section.sectionID === CONFIG.sectionId);
  if (candidates.length !== 1) {
    return snapshot('unknown', 'Dancefloor was missing or ambiguous in the availability response.', now);
  }
  const section = candidates[0];
  if (section.sectionID !== CONFIG.sectionId || section.name.trim().toUpperCase() !== CONFIG.sectionName ||
      typeof section.isSoldOut !== 'boolean') {
    return snapshot('unknown', 'Dancefloor identity or its Boolean availability field changed.', now);
  }
  const evidence = {
    sectionID: section.sectionID, name: section.name, isSoldOut: section.isSoldOut
  };
  ['lowestPriceAvailable', 'availablePricesQuantity'].forEach(key => {
    if (typeof section[key] === 'number' && Number.isFinite(section[key])) evidence[key] = section[key];
  });
  return snapshot(section.isSoldOut ? 'sold_out' : 'available',
    section.isSoldOut ? 'The section API marks Dancefloor as sold out.' :
      'The section API marks Dancefloor as available; checkout is not verified.', now, [evidence]);
}

function fetchJson(url, options) {
  let response;
  try {
    response = UrlFetchApp.fetch(url, Object.assign({
      muteHttpExceptions: true, followRedirects: false,
      validateHttpsCertificates: true
    }, options));
  } catch (_) {
    throw new Error('The ticket site could not be reached.');
  }
  const code = response.getResponseCode();
  if (code < 200 || code >= 300) throw new Error('The ticket site returned HTTP ' + code + '.');
  try {
    return JSON.parse(response.getContentText());
  } catch (_) {
    throw new Error('The ticket site returned an unreadable response.');
  }
}

function fetchSnapshot(now) {
  try {
    const guest = fetchJson(CONFIG.authUrl, {
      method: 'post', payload: '', contentType: 'application/x-www-form-urlencoded',
      headers: {Accept: 'application/json', Referer: CONFIG.eventUrl}
    });
    if (!guest || typeof guest.access_token !== 'string' || !guest.access_token) {
      return snapshot('unknown', 'The public guest session could not be established.', now);
    }
    const payload = fetchJson(CONFIG.sectionsUrl, {
      method: 'get', headers: {
        Accept: 'application/json', Authorization: 'Bearer ' + guest.access_token,
        Referer: CONFIG.eventUrl, Origin: 'https://www.eticket.gt'
      }
    });
    return classifySections(payload, now);
  } catch (_) {
    // Do not log response bodies, request options, tokens, cookies, or exception details.
    return snapshot('unknown', 'The ticket site could not provide a valid availability response.', now);
  }
}

function advanceState(previous, report) {
  const state = JSON.parse(JSON.stringify(previous));
  if (report.status === 'available' && state.last_known_status !== 'available') {
    state.episode_id = report.checked_at;
    state.sent_recipients = [];
  }
  if (report.status === 'available' || report.status === 'sold_out') {
    state.last_known_status = report.status;
  }
  // Unknown observations never reset the known availability or delivery episode.
  state.latest = report;
  return state;
}

function emailContent(report, test) {
  const observed = Utilities.formatDate(new Date(report.checked_at), 'America/Guatemala', 'yyyy-MM-dd HH:mm:ss');
  return {
    subject: (test ? '[TEST] ' : '') + 'Dancefloor available — Martin Garrix Guatemala',
    body: (test ? 'TEST EMAIL — no actual availability change is being reported.\n\nSample of the real alert:\n\n' : '') +
      'Dancefloor is showing as available for Martin Garrix in Guatemala.\n\n' +
      'Observed: ' + observed + ' Guatemala time (UTC-6).\n' +
      'Tickets: ' + CONFIG.eventUrl + '\n\n' +
      "The ticket site's section API explicitly reports Dancefloor as not sold out. " +
      'Availability may change; checkout has not been verified and no tickets were reserved.\n'
  };
}

function canSendAvailability(state, now) {
  const observed = new Date(state.latest.checked_at).getTime();
  const age = now.getTime() - observed;
  return state.latest.status === 'available' && now < new Date(CONFIG.endAt) &&
    Number.isFinite(observed) && age >= -60000 && age <= 20 * 60000;
}

function sendPending(state) {
  if (!canSendAvailability(state, new Date())) return state;
  if (!state.episode_id) throw new Error('The availability episode is missing.');
  let failed = 0;
  const content = emailContent(state.latest, false);
  const pending = CONFIG.recipients.filter(recipient => !state.sent_recipients.includes(recipient));
  for (const recipient of pending) {
    // A fetch or earlier email may have taken long enough to expire this observation.
    if (!canSendAvailability(state, new Date())) break;
    try {
      if (MailApp.getRemainingDailyQuota() < 1) throw new Error('Daily email quota is exhausted.');
      MailApp.sendEmail({to: recipient, subject: content.subject, body: content.body});
    } catch (_) {
      failed += 1;
      continue;
    }
    state.sent_recipients.push(recipient);
    // Persist each accepted recipient before attempting the next one.
    saveState(state);
  }
  state.last_delivery_error = failed ? 'Email delivery failed for ' + failed + ' recipient(s).' : null;
  saveState(state);
  if (failed) throw new Error(state.last_delivery_error);
  return state;
}

function deleteOwnTriggers() {
  for (const trigger of ScriptApp.getProjectTriggers()) {
    if (trigger.getHandlerFunction() === CONFIG.handler) ScriptApp.deleteTrigger(trigger);
  }
}

function withMonitorLock(operation) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) throw new Error('Another monitor execution is still running.');
  try {
    return operation();
  } finally {
    lock.releaseLock();
  }
}

function sanitizedStatus(state) {
  return {
    latest: state.latest, last_known_status: state.last_known_status,
    episode_id: state.episode_id, accepted_recipients: state.sent_recipients.length,
    configured_recipients: CONFIG.recipients.length,
    last_delivery_error: state.last_delivery_error || null
  };
}

/** Manual verification and the sole scheduled handler. May send REAL alerts. */
function runCheck() {
  return withMonitorLock(function () {
    const now = new Date();
    if (now >= new Date(CONFIG.endAt)) {
      // Stop recurrence even if a prior checkpoint cannot be decoded or persisted.
      deleteOwnTriggers();
      let previous;
      try { previous = loadState(); } catch (_) { previous = initialState(); }
      const ended = advanceState(previous, snapshot('ended', 'The event has started; monitoring is complete.', now));
      saveState(ended);
      console.log(JSON.stringify(sanitizedStatus(ended)));
      return sanitizedStatus(ended);
    }
    const previous = loadState();
    let state = advanceState(previous, fetchSnapshot(now));
    saveState(state);
    if (state.latest.status === 'unknown') {
      console.log(JSON.stringify(sanitizedStatus(state)));
      throw new Error(state.latest.reason);
    }
    state = sendPending(state);
    console.log(JSON.stringify(sanitizedStatus(state)));
    return sanitizedStatus(state);
  });
}

/** Run once under the intended sender account. No TEST mail is sent. */
function setupMonitor() {
  ScriptApp.requireAllScopes(ScriptApp.AuthMode.FULL);
  return withMonitorLock(function () {
    const now = new Date();
    if (now >= new Date(CONFIG.endAt)) {
      deleteOwnTriggers();
      throw new Error('The monitoring window has ended; no trigger was installed.');
    }
    // Prove Google's network can read this API before altering the trigger schedule.
    const report = fetchSnapshot(now);
    if (report.status === 'unknown') throw new Error('Setup stopped: a live, known availability result is required.');
    let state = advanceState(loadState(), report);
    saveState(state);
    deleteOwnTriggers();
    ScriptApp.newTrigger(CONFIG.handler).timeBased().everyMinutes(5).create();
    // If setup discovers real availability, report it immediately, without a fake test.
    state = sendPending(state);
    console.log(JSON.stringify(sanitizedStatus(state)));
    return sanitizedStatus(state);
  });
}

/** Inspect sanitized saved state without a ticket request or email. */
function getMonitorStatus() {
  const status = sanitizedStatus(loadState());
  console.log(JSON.stringify(status));
  return status;
}

/** Run manually ONLY when the user explicitly requests a TEST email. */
function sendTestEmail() {
  const content = emailContent({checked_at: new Date().toISOString()}, true);
  let accepted = 0;
  let failed = 0;
  for (const recipient of CONFIG.recipients) {
    try {
      if (MailApp.getRemainingDailyQuota() < 1) throw new Error('Daily email quota is exhausted.');
      MailApp.sendEmail({to: recipient, subject: content.subject, body: content.body});
      accepted += 1;
    } catch (_) {
      failed += 1;
    }
  }
  console.log(JSON.stringify({test: true, accepted_recipients: accepted, failed_recipients: failed}));
  if (failed) throw new Error('TEST email delivery failed for ' + failed + ' recipient(s).');
  return {test: true, accepted_recipients: accepted};
}
