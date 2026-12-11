import { downloadMediaMessage } from '@whiskeysockets/baileys';
import { readFile } from 'node:fs/promises';
import {
  fetchResourceFile,
  sendTextToBackend,
  uploadDocumentToBackend,
} from './backendClient.js';

const MAX_SEEN = 5000;
const seen = new Map();
const rateBuckets = new Map();
const RATE_MAX = Number(process.env.GATEWAY_RATE_LIMIT_MAX || 25);
const RATE_WINDOW_MS = Number(process.env.GATEWAY_RATE_LIMIT_WINDOW_MS || 60000);

export function isDuplicateLocal(id) {
  if (!id) return false;
  if (seen.has(id)) return true;
  seen.set(id, Date.now());
  if (seen.size > MAX_SEEN) {
    const oldestKey = seen.keys().next().value;
    if (oldestKey !== undefined) seen.delete(oldestKey);
  }
  return false;
}

export function allowRate(jid, now = Date.now()) {
  const cutoff = now - RATE_WINDOW_MS;
  let timestamps = rateBuckets.get(jid);
  if (!timestamps) {
    timestamps = [];
    rateBuckets.set(jid, timestamps);
  }
  while (timestamps.length > 0 && timestamps[0] <= cutoff) {
    timestamps.shift();
  }
  if (timestamps.length >= RATE_MAX) {
    return false;
  }
  timestamps.push(now);
  return true;
}

export function isPrivateUserMessage(msg) {
  const jid = msg?.key?.remoteJid;
  if (!jid || msg.key.fromMe) return false;
  if (jid.endsWith('@g.us') || jid.endsWith('@broadcast') || jid === 'status@broadcast') {
    return false;
  }
  return true;
}

export function extractMessageDetails(msg) {
  const content = msg?.message;
  if (!content) return null;
  const jid = msg.key.remoteJid;
  const id = msg.key.id || null;
  const name = msg.pushName || '';
  const adminIdentity = (msg.key.remoteJidAlt || jid).split('@')[0];
  const text = (
    content.conversation ||
    content.extendedTextMessage?.text ||
    content.imageMessage?.caption ||
    content.documentMessage?.caption ||
    ''
  ).trim();

  return {
    jid,
    id,
    name,
    adminIdentity,
    text,
    hasDocument: Boolean(content.documentMessage),
    documentMessage: content.documentMessage || null,
  };
}

export function registerMessageHandler(sock, logger, deps = {}) {
  const sendText = deps.sendTextToBackend || sendTextToBackend;
  const uploadDoc = deps.uploadDocumentToBackend || uploadDocumentToBackend;
  const downloadMedia = deps.downloadMediaMessage || downloadMediaMessage;

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (type !== 'notify') return;
    for (const msg of messages) {
      if (!isPrivateUserMessage(msg)) continue;
      const details = extractMessageDetails(msg);
      if (!details) continue;
      if (isDuplicateLocal(details.id)) continue;

      if (!allowRate(details.jid)) {
        logger.warn({ jid: details.jid }, 'Gateway rate limit hit');
        continue;
      }

      try {
        if (details.hasDocument) {
          const media = await downloadMedia(
            msg,
            'buffer',
            {},
            { logger, reuploadRequest: sock.updateMediaMessage }
          );
          const filename = details.documentMessage.fileName || 'ktu-resource.pdf';
          const mimetype =
            details.documentMessage.mimetype || 'application/octet-stream';
          const result = await uploadDoc(
            details.jid,
            details.adminIdentity,
            media,
            filename,
            mimetype
          );
          await sendResponses(sock, details.jid, result, logger, deps);
          continue;
        }

        if (!details.text) continue;
        const result = await sendText({
          platform_user_id: details.jid,
          display_name: details.name,
          text: details.text,
          message_id: details.id,
          admin_identity: details.adminIdentity,
        });
        await sendResponses(sock, details.jid, result, logger, deps);
      } catch (error) {
        logger.error({ err: error, jid: details.jid }, 'Message processing failed');
        try {
          await sock.sendMessage(details.jid, {
            text: '⚠️ Sorry, the study bot service is temporarily busy. Please try again in a moment.',
          });
        } catch {
          // Ignore secondary send error
        }
      }
    }
  });
}

export async function sendResponses(sock, jid, result, logger, deps = {}) {
  const fetchFile = deps.fetchResourceFile || fetchResourceFile;
  const readLocal = deps.readFile || readFile;

  for (const item of result?.messages || []) {
    if (item.type === 'text' && item.text) {
      await sock.sendMessage(jid, { text: item.text });
    } else if (item.type === 'document') {
      let buffer = null;
      if (item.resource_id) {
        buffer = await fetchFile(item.resource_id);
      } else if (item.path) {
        buffer = await readLocal(item.path);
      }
      if (buffer) {
        await sock.sendMessage(jid, {
          document: buffer,
          mimetype: item.mime_type || 'application/pdf',
          fileName: item.file_name || 'KTU-resource.pdf',
          caption: item.caption || '',
        });
      }
    }
  }

  for (const note of result?.notifications || []) {
    if (!note?.jid || !note?.text) continue;
    try {
      await sock.sendMessage(note.jid, { text: note.text });
      await new Promise((r) => setTimeout(r, 100));
    } catch (err) {
      logger?.warn({ err, target: note.jid }, 'Failed to deliver notification');
    }
  }
}

export function _resetGatewayStateForTests() {
  seen.clear();
  rateBuckets.clear();
}
