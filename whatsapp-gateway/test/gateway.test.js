import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

import { DisconnectReason } from '@whiskeysockets/baileys';
import {
  clearAuthState,
  createAuthSyncManager,
  isValidAuthFilename,
  pushAuthState,
  restoreAuthState,
  validateBackendUrl,
} from '../src/authSync.js';

import {
  _getSentPollsSizeForTests,
  _resetGatewayStateForTests,
  allowRate,
  buildInteractiveButtons,
  extractInteractiveReplyId,
  extractMessageDetails,
  getPollMessage,
  isDuplicateLocal,
  isPrivateUserMessage,
  recordSentPoll,
  resolvePollVoteValue,
  sendInteractiveMessage,
  sendResponses,
} from '../src/messageHandler.js';
import { sendTextToBackend } from '../src/backendClient.js';
import {
  _resetConnectionStateForTests,
  computeBackoffMs,
  handleSocketClose,
} from '../src/connection.js';
import { startHealthServer } from '../src/healthServer.js';

test('isPrivateUserMessage filters groups, broadcasts, and self', () => {
  assert.equal(isPrivateUserMessage({ key: { remoteJid: '919876543210@s.whatsapp.net', fromMe: false } }), true);
  assert.equal(isPrivateUserMessage({ key: { remoteJid: '120363000000@g.us', fromMe: false } }), false);
  assert.equal(isPrivateUserMessage({ key: { remoteJid: 'status@broadcast', fromMe: false } }), false);
  assert.equal(isPrivateUserMessage({ key: { remoteJid: '919876543210@s.whatsapp.net', fromMe: true } }), false);
});

test('extractMessageDetails parses text and document messages', () => {
  const details = extractMessageDetails({
    key: { remoteJid: '919876543210@s.whatsapp.net', id: 'msg-1' },
    pushName: 'Arjun',
    message: { extendedTextMessage: { text: '  search network  ' } },
  });
  assert.equal(details.text, 'search network');
  assert.equal(details.adminIdentity, '919876543210');
  assert.equal(details.hasDocument, false);

  const docDetails = extractMessageDetails({
    key: { remoteJid: '12345@lid', remoteJidAlt: '919999999999@s.whatsapp.net', id: 'msg-2' },
    message: { documentMessage: { fileName: 'notes.pdf', mimetype: 'application/pdf' } },
  });
  assert.equal(docDetails.hasDocument, true);
  assert.equal(docDetails.adminIdentity, '919999999999');
});

test('isDuplicateLocal and allowRate enforce dedup and rate limits', () => {
  _resetGatewayStateForTests();
  assert.equal(isDuplicateLocal('id-1'), false);
  assert.equal(isDuplicateLocal('id-1'), true);

  for (let i = 0; i < 25; i++) {
    assert.equal(allowRate('user-1', 100000 + i), true);
  }
  assert.equal(allowRate('user-1', 100030), false);
});

test('sendResponses sends text, document via fetchResourceFile, and notifications', async () => {
  const sent = [];
  const fakeSock = {
    sendMessage: async (jid, payload) => sent.push({ jid, payload }),
  };
  const fakeFetchFile = async (id) => Buffer.from(`file-${id}`);

  await sendResponses(
    fakeSock,
    '9198@s.whatsapp.net',
    {
      messages: [
        { type: 'text', text: 'Header' },
        { type: 'document', resource_id: 42, file_name: 'lec.docx', mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', caption: 'ECE' },
      ],
      notifications: [{ jid: '9199@s.whatsapp.net', text: 'Admin alert' }],
    },
    null,
    { fetchResourceFile: fakeFetchFile }
  );

  assert.equal(sent.length, 3);
  assert.equal(sent[0].payload.text, 'Header');
  assert.equal(sent[1].payload.fileName, 'lec.docx');
  assert.equal(sent[1].payload.mimetype, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document');
  assert.deepEqual(sent[1].payload.document, Buffer.from('file-42'));
  assert.equal(sent[2].jid, '9199@s.whatsapp.net');
});

test('sendTextToBackend sends Bearer token and parses JSON', async () => {
  process.env.INTERNAL_API_TOKEN = 'unit-token';
  process.env.BACKEND_URL = 'http://127.0.0.1:8000';
  let capturedHeaders;
  const mockFetch = async (_url, opts) => {
    capturedHeaders = opts.headers;
    return { ok: true, json: async () => ({ messages: [{ type: 'text', text: 'ok' }] }) };
  };
  const res = await sendTextToBackend({ platform_user_id: '1@s.whatsapp.net', text: 'hi' }, mockFetch);
  assert.equal(capturedHeaders.Authorization, 'Bearer unit-token');
  assert.equal(res.messages[0].text, 'ok');
});

test('computeBackoffMs grows exponentially and caps around 30s + jitter', () => {
  const d0 = computeBackoffMs(0);
  const d4 = computeBackoffMs(4);
  assert.ok(d0 >= 2000 && d0 <= 3000);
  assert.ok(d4 >= 30000 && d4 <= 31000);
});

test('sendTextToBackend retries once on 503 cold-start response', async () => {
  process.env.INTERNAL_API_TOKEN = 'unit-token';
  process.env.BACKEND_URL = 'https://ktu-backend.onrender.com';
  process.env.BACKEND_RETRY_DELAY_MS = '10';
  let calls = 0;
  const mockFetch = async () => {
    calls += 1;
    if (calls === 1) {
      return { ok: false, status: 503, text: async () => 'Service waking up' };
    }
    return { ok: true, json: async () => ({ messages: [{ type: 'text', text: 'awake' }] }) };
  };
  const res = await sendTextToBackend({ platform_user_id: '1@s.whatsapp.net', text: 'hi' }, mockFetch);
  assert.equal(calls, 2);
  assert.equal(res.messages[0].text, 'awake');
});

test('healthServer exposes /health and /status on assigned port', async () => {
  const server = await startHealthServer(0, '127.0.0.1', () => ({ state: 'open', reconnectAttempt: 0, stopping: false }));
  try {
    const { port } = server.address();
    const res = await fetch(`http://127.0.0.1:${port}/health`);
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.status, 'ok');
    assert.equal(body.whatsapp.state, 'open');

    const miss = await fetch(`http://127.0.0.1:${port}/nonexistent`);
    assert.equal(miss.status, 404);
  } finally {
    await new Promise((r) => server.close(r));
  }
});

test('sendResponses sends poll with selectableCount:1, caches it, and falls back on error', async () => {
  _resetGatewayStateForTests();
  const sent = [];
  const fakeSock = {
    sendMessage: async (jid, payload) => {
      sent.push({ jid, payload });
      return {
        key: { id: 'poll-123' },
        message: {
          messageContextInfo: { messageSecret: Buffer.alloc(32, 7) },
          pollCreationMessageV3: { name: payload.poll.name },
        },
      };
    },
  };

  await sendResponses(
    fakeSock,
    '9198@s.whatsapp.net',
    {
      messages: [
        {
          type: 'poll',
          title: 'Select Scheme',
          options: [
            { label: '2024 Scheme', value: '1' },
            { label: '2019 Scheme', value: '2' },
          ],
          fallback_text: 'Reply 1 or 2',
        },
      ],
    },
    null
  );

  assert.equal(sent.length, 1);
  assert.equal(sent[0].payload.poll.selectableCount, 1);
  assert.ok(getPollMessage('poll-123'));

  // Fallback to text when poll send fails
  const fallbackSent = [];
  const failingSock = {
    sendMessage: async (jid, payload) => {
      if (payload.poll) throw new Error('Poll unsupported');
      fallbackSent.push({ jid, payload });
    },
  };
  await sendResponses(
    failingSock,
    '9198@s.whatsapp.net',
    {
      messages: [
        {
          type: 'poll',
          title: 'Select Scheme',
          options: [{ label: '2024 Scheme', value: '1' }],
          fallback_text: 'Reply 1 or 2',
        },
      ],
    },
    null
  );
  assert.equal(fallbackSent.length, 1);
  assert.equal(fallbackSent[0].payload.text, 'Reply 1 or 2');
});

test('sentPolls cache is bounded at 2000 entries', () => {
  _resetGatewayStateForTests();
  for (let i = 0; i < 2050; i++) {
    recordSentPoll(`p-${i}`, {
      message: { messageContextInfo: { messageSecret: Buffer.alloc(32, 1) } },
      jid: '1@s.whatsapp.net',
      options: [{ label: 'Opt', value: '1' }],
    });
  }
  assert.equal(_getSentPollsSizeForTests(), 2000);
  assert.equal(getPollMessage('p-0'), undefined);
  assert.ok(getPollMessage('p-2049'));
});

test('resolvePollVoteValue decrypts vote and maps to backend value, ignoring unknown polls', () => {
  _resetGatewayStateForTests();
  recordSentPoll('poll-abc', {
    message: {
      messageContextInfo: { messageSecret: Buffer.alloc(32, 9) },
      pollCreationMessageV3: {
        options: [{ optionName: '1️⃣ Notes' }, { optionName: '2️⃣ PYQ' }],
      },
    },
    jid: '9198@s.whatsapp.net',
    options: [
      { label: '1️⃣ Notes', value: '1' },
      { label: '2️⃣ PYQ', value: '2' },
    ],
  });

  const fakeSock = { user: { id: '919999:1@s.whatsapp.net' } };
  const voteMsg = {
    key: { remoteJid: '9198@s.whatsapp.net', id: 'vote-1' },
    message: {
      pollUpdateMessage: {
        pollCreationMessageKey: { id: 'poll-abc' },
        vote: { encPayload: Buffer.from('x'), encIv: Buffer.from('y') },
      },
    },
  };

  const mapped = resolvePollVoteValue(voteMsg, fakeSock, null, {
    decryptPollVote: () => ({ selectedOptions: [Buffer.from('hash')] }),
    getAggregateVotesInPollMessage: () => [
      { name: '1️⃣ Notes', voters: ['9198@s.whatsapp.net'] },
      { name: '2️⃣ PYQ', voters: [] },
    ],
  });
  assert.equal(mapped, '1');

  // Unknown poll id returns null safely
  const unknownVote = {
    key: { remoteJid: '9198@s.whatsapp.net', id: 'vote-2' },
    message: {
      pollUpdateMessage: {
        pollCreationMessageKey: { id: 'unknown-poll' },
        vote: { encPayload: Buffer.from('x'), encIv: Buffer.from('y') },
      },
    },
  };
  assert.equal(resolvePollVoteValue(unknownVote, fakeSock, null), null);
});

test('authSync validates filenames and enforces HTTPS for remote URLs', () => {
  assert.equal(isValidAuthFilename('creds.json'), true);
  assert.equal(isValidAuthFilename('pre-key-12.json'), true);
  assert.equal(isValidAuthFilename('../creds.json'), false);
  assert.equal(isValidAuthFilename('keys/pre-key-1.json'), false);
  assert.equal(isValidAuthFilename('creds.txt'), false);

  assert.equal(validateBackendUrl('http://127.0.0.1:8000'), 'http://127.0.0.1:8000');
  assert.equal(validateBackendUrl('https://ktu.onrender.com/'), 'https://ktu.onrender.com');
  assert.throws(() => validateBackendUrl('http://ktu.onrender.com'), /HTTPS/);
});

test('authSync restoreAuthState restores atomically and protects valid local creds', async () => {
  process.env.INTERNAL_API_TOKEN = 'unit-token';
  const dir = await mkdtemp(path.join(os.tmpdir(), 'ktu-auth-'));
  try {
    const credsB64 = Buffer.from(JSON.stringify({ noiseKey: { public: 'abc' } })).toString('base64');
    const keyB64 = Buffer.from(JSON.stringify({ k: 1 })).toString('base64');
    const res = await restoreAuthState(dir, null, {
      backendUrl: 'https://ktu.onrender.com',
      retryDelayMs: 5,
      fetchImpl: async () => ({
        ok: true,
        json: async () => ({
          files: [
            { filename: 'creds.json', content_b64: credsB64 },
            { filename: 'pre-key-1.json', content_b64: keyB64 },
            { filename: '../evil.json', content_b64: keyB64 },
          ],
        }),
      }),
    });
    assert.equal(res.restored, true);
    assert.equal(res.count, 2);
    const restoredCreds = JSON.parse(await readFile(path.join(dir, 'creds.json'), 'utf8'));
    assert.equal(restoredCreds.noiseKey.public, 'abc');

    // Empty remote state must NOT overwrite valid local creds
    const res2 = await restoreAuthState(dir, null, {
      backendUrl: 'https://ktu.onrender.com',
      retryDelayMs: 5,
      fetchImpl: async () => ({ ok: true, json: async () => ({ files: [] }) }),
    });
    assert.equal(res2.restored, false);
    assert.equal(res2.reason, 'local_present');
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('authSync pushAuthState retries 503 and createAuthSyncManager debounces', async () => {
  process.env.INTERNAL_API_TOKEN = 'unit-token';
  const dir = await mkdtemp(path.join(os.tmpdir(), 'ktu-push-'));
  try {
    await writeFile(path.join(dir, 'creds.json'), JSON.stringify({ registrationId: 42 }));
    await writeFile(path.join(dir, 'pre-key-7.json'), JSON.stringify({ id: 7 }));

    let calls = 0;
    let lastBody;
    const mockFetch = async (_url, opts) => {
      calls += 1;
      if (calls === 1) return { ok: false, status: 503 };
      lastBody = JSON.parse(opts.body);
      return { ok: true, json: async () => ({ status: 'ok' }) };
    };

    const pushed = await pushAuthState(dir, null, {
      backendUrl: 'https://ktu.onrender.com',
      retryDelayMs: 5,
      fetchImpl: mockFetch,
    });
    assert.equal(pushed.synced, true);
    assert.equal(calls, 2);
    assert.equal(lastBody.files.length, 2);

    // Debounce test: 3 rapid scheduleSync calls result in 1 PUT
    let syncCalls = 0;
    const mgr = createAuthSyncManager(dir, null, {
      debounceMs: 30,
      backendUrl: 'https://ktu.onrender.com',
      retryDelayMs: 5,
      fetchImpl: async () => {
        syncCalls += 1;
        return { ok: true, json: async () => ({ status: 'ok' }) };
      },
    });
    mgr.scheduleSync();
    mgr.scheduleSync();
    mgr.scheduleSync();
    await new Promise((r) => setTimeout(r, 90));
    assert.equal(syncCalls, 1);
    mgr.cancel();
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('sendResponses delivers student notifications to recipient JIDs, deduplicates retries, and survives send errors', async () => {
  _resetGatewayStateForTests();
  const delivered = [];
  const fakeSock = {
    sendMessage: async (jid, payload) => {
      if (jid === '918888888801@s.whatsapp.net') {
        throw new Error('Transient WA error');
      }
      delivered.push({ jid, text: payload.text });
    },
  };

  const backendResult = {
    messages: [{ type: 'text', text: '✅ Saved *ch1.pdf* for PCECT303.' }],
    notifications: [
      {
        notification_id: 'fulfill:1:918888888801@s.whatsapp.net',
        jid: '918888888801@s.whatsapp.net',
        text: '🎉 Notes ready!',
      },
      {
        notification_id: 'fulfill:1:918888888802@s.whatsapp.net',
        jid: '918888888802@s.whatsapp.net',
        text: '🎉 Notes ready!',
      },
    ],
  };

  await sendResponses(fakeSock, '919999999999@s.whatsapp.net', backendResult, null);
  assert.equal(delivered.length, 2);
  assert.equal(delivered[0].jid, '919999999999@s.whatsapp.net');
  assert.equal(delivered[1].jid, '918888888802@s.whatsapp.net');

  // Replay same notifications -> deduplicated by notification_id
  await sendResponses(fakeSock, '919999999999@s.whatsapp.net', backendResult, null);
  assert.equal(delivered.length, 3); // only admin text re-sent, not duplicate student notifications
});

test('clearAuthState cancels sync, removes local dir, and calls DELETE /internal/auth-state with retry', async () => {
  process.env.INTERNAL_API_TOKEN = 'unit-token';
  const dir = await mkdtemp(path.join(os.tmpdir(), 'ktu-clear-'));
  await writeFile(path.join(dir, 'creds.json'), JSON.stringify({ noiseKey: { public: 'abc' } }));

  let cancelled = false;
  let deleteCalls = 0;
  const res = await clearAuthState(dir, null, {
    backendUrl: 'https://ktu.onrender.com',
    retryDelayMs: 5,
    syncManager: { cancel: () => { cancelled = true; } },
    fetchImpl: async (_url, opts) => {
      assert.equal(opts.method, 'DELETE');
      deleteCalls += 1;
      if (deleteCalls === 1) return { ok: false, status: 503 };
      return { ok: true, json: async () => ({ status: 'ok', deleted: 1 }) };
    },
  });

  assert.equal(cancelled, true);
  assert.equal(deleteCalls, 2);
  assert.equal(res.cleared, true);
  await assert.rejects(() => readFile(path.join(dir, 'creds.json'), 'utf8'));
});

test('handleSocketClose recovers from 401 loggedOut, prevents duplicate reconnects, and caps retries', async () => {
  _resetConnectionStateForTests();
  let clearCalls = 0;
  let cancelCalls = 0;
  let startCalls = 0;

  const first = await handleSocketClose({
    code: DisconnectReason.loggedOut,
    syncManager: { cancel: () => { cancelCalls += 1; } },
    clearFn: async () => {
      clearCalls += 1;
      return { cleared: true };
    },
    startFn: async () => {
      startCalls += 1;
    },
    backoffFn: () => 20,
  });
  assert.equal(first.scheduled, true);
  assert.equal(clearCalls, 1);
  assert.equal(cancelCalls, 1);

  // Duplicate close while timer is pending is ignored (single-flight)
  const dup = await handleSocketClose({
    code: DisconnectReason.loggedOut,
    clearFn: async () => ({ cleared: true }),
    startFn: async () => {},
    backoffFn: () => 20,
  });
  assert.equal(dup.scheduled, false);

  await new Promise((r) => setTimeout(r, 40));
  assert.equal(startCalls, 1);

  // Exceeding MAX_LOGGED_OUT_RECOVERIES (3) halts loop
  for (let i = 0; i < 2; i++) {
    await handleSocketClose({
      code: DisconnectReason.loggedOut,
      clearFn: async () => ({ cleared: true }),
      startFn: async () => {},
      backoffFn: () => 10,
    });
    await new Promise((r) => setTimeout(r, 25));
  }
  const halted = await handleSocketClose({
    code: DisconnectReason.loggedOut,
    clearFn: async () => ({ cleared: true }),
    startFn: async () => {},
    backoffFn: () => 10,
  });
  assert.equal(halted.scheduled, false);
  assert.equal(halted.reason, 'max_logged_out_reached');
  _resetConnectionStateForTests();
});

test('buildInteractiveButtons uses quick_reply for <=3 options and single_select for >3', () => {
  const quick = buildInteractiveButtons({
    title: 'Scheme',
    options: [
      { label: '2024 Scheme', value: '1' },
      { label: '2019 Scheme', value: '2' },
    ],
  });
  assert.equal(quick.flowName, 'quick_reply');
  assert.equal(quick.buttons.length, 2);

  const list = buildInteractiveButtons({
    title: 'Main Menu',
    options: [
      { label: '1. Notes', value: '1' },
      { label: '2. Search', value: '2' },
      { label: '3. Request', value: '3' },
      { label: '4. Trending', value: '4' },
    ],
  });
  assert.equal(list.flowName, 'single_select');
  assert.equal(list.buttons[0].name, 'single_select');
});

test('extractInteractiveReplyId parses nativeFlowResponseMessage, buttonsResponseMessage, and listResponseMessage', () => {
  assert.equal(
    extractInteractiveReplyId({
      interactiveResponseMessage: {
        nativeFlowResponseMessage: { paramsJson: JSON.stringify({ id: '2' }) },
      },
    }),
    '2'
  );
  assert.equal(
    extractInteractiveReplyId({ buttonsResponseMessage: { selectedButtonId: '1' } }),
    '1'
  );
  assert.equal(
    extractInteractiveReplyId({
      listResponseMessage: { singleSelectReply: { selectedRowId: 'back' } },
    }),
    'back'
  );
});

test('sendInteractiveMessage relays NativeFlow message and falls back to text on error', async () => {
  const relayed = [];
  const okSock = {
    user: { id: '919999:1@s.whatsapp.net' },
    relayMessage: async (jid, message, opts) => relayed.push({ jid, message, opts }),
  };
  await sendInteractiveMessage(
    okSock,
    '9198@s.whatsapp.net',
    {
      title: 'Scheme',
      body: 'Choose',
      options: [{ label: '2024', value: '1' }],
      fallback_text: 'Reply 1',
    },
    null
  );
  assert.equal(relayed.length, 1);
  assert.equal(relayed[0].opts.additionalNodes[0].tag, 'biz');

  const fallback = [];
  const failSock = {
    user: { id: '919999:1@s.whatsapp.net' },
    relayMessage: async () => { throw new Error('Relay blocked'); },
    sendMessage: async (jid, payload) => fallback.push({ jid, payload }),
  };
  await sendInteractiveMessage(
    failSock,
    '9198@s.whatsapp.net',
    {
      title: 'Scheme',
      body: 'Choose',
      options: [{ label: '2024', value: '1' }],
      fallback_text: 'Reply 1',
    },
    null
  );
  assert.equal(fallback.length, 1);
  assert.equal(fallback[0].payload.text, 'Reply 1');
});
