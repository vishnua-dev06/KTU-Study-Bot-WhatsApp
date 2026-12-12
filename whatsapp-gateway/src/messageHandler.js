import {
  decryptPollVote,
  downloadMediaMessage,
  generateWAMessageFromContent,
  getAggregateVotesInPollMessage,
  jidNormalizedUser,
  proto,
} from '@whiskeysockets/baileys';
import { readFile } from 'node:fs/promises';
import {
  fetchResourceFile,
  sendTextToBackend,
  uploadDocumentToBackend,
} from './backendClient.js';

const MAX_SEEN = 5000;
const MAX_POLLS = 2000;
const MAX_NOTIFICATIONS = 2000;
const POLL_TTL_MS = 24 * 60 * 60 * 1000;
const seen = new Map();
const sentPolls = new Map();
const sentNotifications = new Map();
const rateBuckets = new Map();
const RATE_MAX = Number(process.env.GATEWAY_RATE_LIMIT_MAX || 25);
const RATE_WINDOW_MS = Number(process.env.GATEWAY_RATE_LIMIT_WINDOW_MS || 60000);

export function recordSentPoll(pollId, { message, jid, options }) {
  if (!pollId || !message || !Array.isArray(options)) return;
  if (sentPolls.size >= MAX_POLLS && !sentPolls.has(pollId)) {
    const oldestKey = sentPolls.keys().next().value;
    if (oldestKey !== undefined) sentPolls.delete(oldestKey);
  }
  sentPolls.set(pollId, {
    message,
    jid,
    labels: options.map((o) => o.label),
    optionMap: new Map(options.map((o) => [o.label, o.value])),
    createdAt: Date.now(),
  });
}

export function getSentPoll(pollId, now = Date.now()) {
  if (!pollId) return null;
  const entry = sentPolls.get(pollId);
  if (!entry) return null;
  if (now - entry.createdAt > POLL_TTL_MS) {
    sentPolls.delete(pollId);
    return null;
  }
  return entry;
}

export function getPollMessage(pollId) {
  return getSentPoll(pollId)?.message;
}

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

export function extractInteractiveReplyId(content) {
  const nativeJson = content?.interactiveResponseMessage?.nativeFlowResponseMessage?.paramsJson;
  if (nativeJson) {
    try {
      const parsed = JSON.parse(nativeJson);
      if (parsed?.id !== undefined && parsed?.id !== null) {
        return String(parsed.id);
      }
    } catch {
      // Ignore malformed nativeFlowResponseMessage JSON
    }
  }
  return (
    content?.buttonsResponseMessage?.selectedButtonId ||
    content?.listResponseMessage?.singleSelectReply?.selectedRowId ||
    content?.templateButtonReplyMessage?.selectedId ||
    ''
  );
}

export function extractMessageDetails(msg) {
  const content = msg?.message;
  if (!content) return null;
  const jid = msg.key.remoteJid;
  const id = msg.key.id || null;
  const name = msg.pushName || '';
  const adminIdentity = (msg.key.remoteJidAlt || jid).split('@')[0];
  const interactiveId = extractInteractiveReplyId(content);
  const text = (
    interactiveId ||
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
    hasPollUpdate: Boolean(content.pollUpdateMessage),
    pollUpdateMessage: content.pollUpdateMessage || null,
  };
}

export function resolvePollVoteValue(msg, sock, logger, deps = {}) {
  const pollUpdate = msg?.message?.pollUpdateMessage;
  if (!pollUpdate?.pollCreationMessageKey || !pollUpdate?.vote) return null;

  const creationMsgKey = pollUpdate.pollCreationMessageKey;
  const pollEntry = getSentPoll(creationMsgKey.id);
  if (!pollEntry) {
    logger?.warn({ pollId: creationMsgKey.id }, 'Unknown or expired poll vote ignored');
    return null;
  }

  const pollEncKey = pollEntry.message?.messageContextInfo?.messageSecret;
  if (!pollEncKey) {
    logger?.warn({ pollId: creationMsgKey.id }, 'Missing pollEncKey for poll vote');
    return null;
  }

  const normalizeJid = deps.jidNormalizedUser || jidNormalizedUser;
  const decryptVote = deps.decryptPollVote || decryptPollVote;
  const aggregateVotes = deps.getAggregateVotesInPollMessage || getAggregateVotesInPollMessage;

  const pollCreatorJid = normalizeJid(sock?.user?.id || '');
  const voterJid = normalizeJid(msg.key.participant || msg.key.remoteJid || '');

  try {
    const voteMsg = decryptVote(pollUpdate.vote, {
      pollEncKey,
      pollCreatorJid,
      pollMsgId: creationMsgKey.id,
      voterJid,
    });
    const aggregated = aggregateVotes(
      {
        message: pollEntry.message,
        pollUpdates: [{ pollUpdateMessageKey: msg.key, vote: voteMsg }],
      },
      pollCreatorJid
    );
    const chosen = (aggregated || []).find((opt) => opt.voters && opt.voters.length > 0);
    if (!chosen) return null;
    const mapped = pollEntry.optionMap.get(chosen.name);
    if (!mapped) {
      logger?.warn({ chosen: chosen.name }, 'Poll vote did not match known option map');
      return null;
    }
    return mapped;
  } catch (err) {
    logger?.warn({ err, pollId: creationMsgKey.id }, 'Failed to decrypt poll vote');
    return null;
  }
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
        if (details.hasPollUpdate) {
          const mappedValue = resolvePollVoteValue(msg, sock, logger, deps);
          if (!mappedValue) continue;
          const result = await sendText({
            platform_user_id: details.jid,
            display_name: details.name,
            text: mappedValue,
            message_id: details.id,
            admin_identity: details.adminIdentity,
          });
          await sendResponses(sock, details.jid, result, logger, deps);
          continue;
        }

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

export function buildInteractiveButtons(item) {
  const options = Array.isArray(item?.options) ? item.options : [];
  if (options.length <= 3) {
    return {
      flowName: 'quick_reply',
      buttons: options.map((opt) => ({
        name: 'quick_reply',
        buttonParamsJson: JSON.stringify({
          display_text: String(opt.label || opt.value).slice(0, 24),
          id: String(opt.value),
        }),
      })),
    };
  }
  return {
    flowName: 'single_select',
    buttons: [
      {
        name: 'single_select',
        buttonParamsJson: JSON.stringify({
          title: '📋 Choose Option',
          sections: [
            {
              title: String(item.title || 'Menu').slice(0, 24),
              rows: options.map((opt) => {
                const label = String(opt.label || opt.value);
                return {
                  title: label.slice(0, 24),
                  description: label.length > 24 ? label.slice(0, 72) : '',
                  id: String(opt.value),
                };
              }),
            },
          ],
        }),
      },
    ],
  };
}

export async function sendInteractiveMessage(sock, jid, item, logger, deps = {}) {
  if (process.env.INTERACTIVE_MODE === 'text') {
    if (item.fallback_text) {
      await sock.sendMessage(jid, { text: item.fallback_text });
    }
    return;
  }

  const buildMsg = deps.generateWAMessageFromContent || generateWAMessageFromContent;
  const IM = proto.Message.InteractiveMessage;
  const { flowName, buttons } = buildInteractiveButtons(item);
  const userJid = sock?.user?.id ? jidNormalizedUser(sock.user.id) : jid;

  try {
    const waMsg = buildMsg(
      jid,
      {
        viewOnceMessage: {
          message: {
            messageContextInfo: {
              deviceListMetadata: {},
              deviceListMetadataVersion: 2,
            },
            interactiveMessage: IM.create({
              header: IM.Header.create({
                title: String(item.title || '').slice(0, 60),
                hasMediaAttachment: false,
              }),
              body: IM.Body.create({
                text: String(item.body || item.fallback_text || ''),
              }),
              footer: IM.Footer.create({
                text: String(item.footer || 'Tap a button or reply with a number'),
              }),
              nativeFlowMessage: IM.NativeFlowMessage.create({
                buttons,
              }),
            }),
          },
        },
      },
      { userJid }
    );

    await sock.relayMessage(jid, waMsg.message, {
      messageId: waMsg.key.id,
      additionalNodes: [
        {
          tag: 'biz',
          attrs: {},
          content: [
            {
              tag: 'interactive',
              attrs: { type: 'native_flow', v: '1' },
              content: [{ tag: 'native_flow', attrs: { name: flowName } }],
            },
          ],
        },
      ],
    });
  } catch (err) {
    logger?.warn({ err, jid }, 'Interactive button send failed; falling back to text');
    if (item.fallback_text) {
      await sock.sendMessage(jid, { text: item.fallback_text });
    }
  }
}

export async function sendResponses(sock, jid, result, logger, deps = {}) {
  const fetchFile = deps.fetchResourceFile || fetchResourceFile;
  const readLocal = deps.readFile || readFile;

  for (const item of result?.messages || []) {
    if (item.type === 'text' && item.text) {
      await sock.sendMessage(jid, { text: item.text });
    } else if (item.type === 'interactive' && Array.isArray(item.options)) {
      await sendInteractiveMessage(sock, jid, item, logger, deps);
    } else if (item.type === 'poll' && item.title && Array.isArray(item.options)) {
      try {
        const sent = await sock.sendMessage(jid, {
          poll: {
            name: item.title,
            values: item.options.map((o) => o.label),
            selectableCount: 1,
          },
        });
        if (sent?.key?.id && sent?.message) {
          recordSentPoll(sent.key.id, {
            message: sent.message,
            jid,
            options: item.options,
          });
        }
      } catch (err) {
        logger?.warn({ err, jid }, 'Poll send failed; falling back to text');
        if (item.fallback_text) {
          await sock.sendMessage(jid, { text: item.fallback_text });
        }
      }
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
    if (note.notification_id) {
      if (sentNotifications.has(note.notification_id)) continue;
      if (sentNotifications.size >= MAX_NOTIFICATIONS) {
        const oldest = sentNotifications.keys().next().value;
        if (oldest !== undefined) sentNotifications.delete(oldest);
      }
      sentNotifications.set(note.notification_id, Date.now());
    }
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
  sentPolls.clear();
  sentNotifications.clear();
  rateBuckets.clear();
}

export function _getSentPollsSizeForTests() {
  return sentPolls.size;
}
