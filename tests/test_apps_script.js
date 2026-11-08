const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(__dirname + '/../apps-script/Code.gs', 'utf8');
const NOW = '2026-11-08T12:00:00Z';
const fixture = [
  {sectionID: 51665, name: 'VIP', isSoldOut: false},
  {sectionID: 51668, name: 'DANCEFLOOR', isSoldOut: true, lowestPriceAvailable: 790, availablePricesQuantity: 1}
];

function harness(when = NOW) {
  let clockTime = when;
  const properties = {};
  const sent = [];
  const logs = [];
  const removed = [];
  const created = [];
  let fetchCount = 0;
  let propertyReads = 0;
  let propertyWrites = 0;
  let failRecipient = null;
  let fetchFailure = false;
  let advanceAfterSend = null;
  let payload = JSON.parse(JSON.stringify(fixture));
  const own = {getHandlerFunction: () => 'runCheck'};
  const unrelated = {getHandlerFunction: () => 'otherHandler'};
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [clockTime])); }
  }
  const context = vm.createContext({
    Date: Clock,
    console: {log: value => logs.push(value)},
    PropertiesService: {getScriptProperties: () => ({
      getProperty: key => { propertyReads++; return properties[key] || null; },
      setProperty: (key, value) => { propertyWrites++; properties[key] = value; }
    })},
    Utilities: {formatDate: () => '2026-11-08 06:00:00'},
    LockService: {getScriptLock: () => ({tryLock: () => true, releaseLock: () => {}})},
    UrlFetchApp: {fetch: (url, options) => {
      fetchCount++;
      assert.equal(options.followRedirects, false);
      assert.equal(options.validateHttpsCertificates, true);
      if (fetchFailure) throw new Error('private-token-secret');
      if (url.includes('getGuestToken')) {
        assert.equal(options.method, 'post');
        return {getResponseCode: () => 200, getContentText: () => JSON.stringify({access_token: 'private-token-secret'})};
      }
      assert.equal(options.method, 'get');
      assert.equal(options.headers.Authorization, 'Bearer private-token-secret');
      return {getResponseCode: () => 200, getContentText: () => JSON.stringify(payload)};
    }},
    MailApp: {
      getRemainingDailyQuota: () => 100,
      sendEmail: message => {
        assert.ok(!message.to.includes(','), 'Each recipient receives a separate message');
        if (message.to === failRecipient) throw new Error('private-delivery-secret');
        sent.push(message);
        if (advanceAfterSend) clockTime = advanceAfterSend;
      }
    },
    ScriptApp: {
      AuthMode: {FULL: 'FULL'}, requireAllScopes: () => {},
      getProjectTriggers: () => [own, unrelated],
      deleteTrigger: trigger => removed.push(trigger.getHandlerFunction()),
      newTrigger: handler => ({timeBased: () => ({everyMinutes: interval => ({create: () => created.push({handler, interval, fetchCount})})})})
    }
  });
  vm.runInContext(source, context);
  return {
    call: (name, ...args) => context[name](...args),
    state: () => JSON.parse(Object.values(properties)[0]),
    sent, logs, removed, created,
    counts: () => ({fetchCount, propertyReads, propertyWrites}),
    setAvailable: value => { payload[1].isSoldOut = !value; },
    failRecipient: value => { failRecipient = value; },
    failFetch: value => { fetchFailure = value; },
    setClock: value => { clockTime = value; },
    advanceAfterSend: value => { advanceAfterSend = value; },
    corruptState: value => { properties.DANCEFLOOR_MONITOR_V1 = value; }
  };
}

let passed = 0;
function test(name, operation) {
  operation();
  passed++;
  console.log('PASS ' + name);
}

test('Only strict matching Boolean availability can trigger an alert', () => {
  const h = harness();
  assert.equal(h.call('classifySections', fixture, new Date(NOW)).status, 'sold_out');
  const available = JSON.parse(JSON.stringify(fixture));
  available[1].isSoldOut = false;
  assert.equal(h.call('classifySections', available, new Date(NOW)).status, 'available');
  for (const value of [0, 1, 'false', 'true', null, undefined]) {
    available[1].isSoldOut = value;
    assert.equal(h.call('classifySections', available, new Date(NOW)).status, 'unknown');
  }
  assert.equal(h.call('classifySections', fixture.slice(0, 1), new Date(NOW)).status, 'unknown');
  assert.equal(h.call('classifySections', fixture.concat(fixture[1]), new Date(NOW)).status, 'unknown');
  assert.equal(h.call('classifySections', [null, fixture[1]], new Date(NOW)).status, 'unknown');
  assert.equal(h.call('classifySections', [{sectionID: true, name: 'VIP'}, fixture[1]], new Date(NOW)).status, 'unknown');
  assert.equal(h.call('classifySections', [{...fixture[1], sectionID: 999}], new Date(NOW)).status, 'unknown');
});

test('Unknown preserves the sent availability episode; reopening starts another', () => {
  const h = harness();
  h.setAvailable(true);
  h.call('runCheck');
  assert.equal(h.sent.length, 2);
  h.call('runCheck');
  assert.equal(h.sent.length, 2);
  h.failFetch(true);
  assert.throws(() => h.call('runCheck'), /valid availability response/);
  assert.equal(h.state().latest.status, 'unknown');
  assert.equal(h.state().last_known_status, 'available');
  assert.equal(h.state().sent_recipients.length, 2);
  h.failFetch(false);
  h.call('runCheck');
  assert.equal(h.sent.length, 2);
  h.setAvailable(false);
  h.call('runCheck');
  h.setAvailable(true);
  h.call('runCheck');
  assert.equal(h.sent.length, 4);
  assert.ok(!JSON.stringify(h.logs).includes('private-token-secret'));
});

test('A partial failure persists the accepted recipient and retries only the other', () => {
  const h = harness();
  h.setAvailable(true);
  h.failRecipient('darlingnanin@gmail.com');
  assert.throws(() => h.call('runCheck'), /delivery failed for 1/);
  assert.equal(h.sent.length, 1);
  assert.deepEqual(h.state().sent_recipients, ['rompich.rudik@gmail.com']);
  h.failRecipient(null);
  h.call('runCheck');
  assert.equal(h.sent.length, 2);
  assert.equal(h.sent[1].to, 'darlingnanin@gmail.com');
  assert.equal(h.state().last_delivery_error, null);
});

test('Setup refuses unknown; known setup installs one own trigger without TEST mail', () => {
  const h = harness();
  h.failFetch(true);
  assert.throws(() => h.call('setupMonitor'), /live, known availability/);
  assert.equal(h.removed.length, 0);
  assert.equal(h.created.length, 0);
  h.failFetch(false);
  h.call('setupMonitor');
  assert.deepEqual(h.removed, ['runCheck']);
  assert.equal(h.created.length, 1);
  assert.equal(h.created[0].handler, 'runCheck');
  assert.equal(h.created[0].interval, 5);
  assert.ok(h.created[0].fetchCount >= 2);
  assert.equal(h.sent.length, 0);
});

test('Expiry deletes only own triggers without inventory requests or email', () => {
  const h = harness('2026-11-14T02:00:00Z');
  h.call('runCheck');
  assert.equal(h.counts().fetchCount, 0);
  assert.equal(h.sent.length, 0);
  assert.equal(h.state().latest.status, 'ended');
  assert.deepEqual(h.removed, ['runCheck']);
});

test('Expiry removes recurrence and writes ended even with a corrupt saved checkpoint', () => {
  const h = harness('2026-11-14T02:00:00Z');
  h.corruptState('{broken-json');
  h.call('runCheck');
  assert.deepEqual(h.removed, ['runCheck']);
  assert.equal(h.counts().fetchCount, 0);
  assert.equal(h.sent.length, 0);
  assert.equal(h.state().latest.status, 'ended');
});

test('Email accepts only fresh observations within the actual monitoring window', () => {
  const available = JSON.parse(JSON.stringify(fixture));
  available[1].isSoldOut = false;
  const cases = [
    {now: NOW, observed: '2026-11-08T11:40:00Z', expected: 2},
    {now: NOW, observed: '2026-11-08T11:39:59Z', expected: 0},
    {now: NOW, observed: '2026-11-08T12:01:00Z', expected: 2},
    {now: NOW, observed: '2026-11-08T12:01:01Z', expected: 0},
    {now: '2026-11-14T02:00:00Z', observed: '2026-11-14T01:59:50Z', expected: 0}
  ];
  for (const {now, observed, expected} of cases) {
    const h = harness(observed);
    const state = h.call('advanceState', h.call('initialState'),
      h.call('classifySections', available, new Date(observed)));
    h.setClock(now); // Simulate time passing while a response was in flight.
    h.call('sendPending', state);
    assert.equal(h.sent.length, expected, JSON.stringify({now, observed}));
  }
});

test('Email rechecks expiry between recipients and preserves the one already accepted', () => {
  const h = harness('2026-11-14T01:59:59Z');
  h.setAvailable(true);
  h.advanceAfterSend('2026-11-14T02:00:01Z');
  h.call('runCheck');
  assert.equal(h.sent.length, 1);
  assert.deepEqual(h.state().sent_recipients, ['rompich.rudik@gmail.com']);
});

test('Manual TEST has no inventory or checkpoint interaction', () => {
  const h = harness();
  h.call('sendTestEmail');
  assert.deepEqual(h.counts(), {fetchCount: 0, propertyReads: 0, propertyWrites: 0});
  assert.equal(h.sent.length, 2);
  assert.ok(h.sent.every(message => message.subject.startsWith('[TEST] ') && message.body.startsWith('TEST EMAIL')));
});

test('Status inspection only reads saved state', () => {
  const h = harness();
  h.call('getMonitorStatus');
  assert.equal(h.counts().fetchCount, 0);
  assert.equal(h.counts().propertyWrites, 0);
  assert.equal(h.sent.length, 0);
});

console.log(passed + ' functional tests passed; no network or email was used.');
