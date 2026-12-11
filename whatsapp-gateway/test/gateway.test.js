import test from 'node:test';
import assert from 'node:assert/strict';

import {
  _resetGatewayStateForTests,
  allowRate,
  extractMessageDetails,
  isDuplicateLocal,
  isPrivateUserMessage,
  sendResponses,
} from '../src/messageHandler.js';
import { sendTextToBackend } from '../src/backendClient.js';
import { computeBackoffMs } from '../src/connection.js';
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
