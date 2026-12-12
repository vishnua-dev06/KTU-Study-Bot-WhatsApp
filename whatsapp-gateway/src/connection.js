import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  fetchLatestWaWebVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys';
import qrcode from 'qrcode-terminal';
import pino from 'pino';
import { createAuthSyncManager, restoreAuthState } from './authSync.js';
import { getPollMessage, registerMessageHandler } from './messageHandler.js';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });
const AUTH_DIR = process.env.AUTH_DIR || './auth_info_baileys';

let reconnectTimer = null;
let reconnectAttempt = 0;
let stopping = false;
let currentSocket = null;
let authSyncManager = null;
let connectionState = 'disconnected';

export function getConnectionStatus() {
  return { state: connectionState, reconnectAttempt, stopping };
}

export function computeBackoffMs(attempt) {
  const base = Math.min(30000, 2000 * Math.pow(2, attempt));
  const jitter = Math.floor(Math.random() * 1000);
  return base + jitter;
}

export async function startWhatsApp() {
  if (stopping) return null;
  if (currentSocket) {
    try {
      currentSocket.ev.removeAllListeners();
      currentSocket.end(undefined);
    } catch {
      // Ignore cleanup errors on stale socket
    }
    currentSocket = null;
  }

  await restoreAuthState(AUTH_DIR, logger);
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  if (!authSyncManager) {
    authSyncManager = createAuthSyncManager(AUTH_DIR, logger);
  }
  const origKeysSet = state.keys.set.bind(state.keys);
  state.keys.set = async (data) => {
    await origKeysSet(data);
    authSyncManager?.scheduleSync();
  };

  let version;
  try {
    const waInfo = await fetchLatestWaWebVersion({});
    version = waInfo?.version;
  } catch {
    try {
      const baileysInfo = await fetchLatestBaileysVersion();
      version = baileysInfo?.version;
    } catch {
      version = undefined;
    }
  }
  logger.info({ version }, 'Initializing WhatsApp socket');

  connectionState = 'connecting';
  const sock = makeWASocket({
    ...(version ? { version } : {}),
    auth: state,
    logger,
    printQRInTerminal: false,
    markOnlineOnConnect: false,
    syncFullHistory: false,
    browser: Browsers.ubuntu('Chrome'),
    getMessage: async (key) => getPollMessage(key?.id),
  });
  currentSocket = sock;

  sock.ev.on('creds.update', async () => {
    await saveCreds();
    authSyncManager?.scheduleSync();
  });
  const pairingPhone = (process.env.WHATSAPP_PAIRING_PHONE || '').replace(/\D/g, '');
  let pairingRequested = false;

  sock.ev.on('connection.update', async ({ connection, qr, lastDisconnect }) => {
    if (qr) {
      connectionState = 'qr_pending';
      if (pairingPhone && !state.creds.registered && !pairingRequested) {
        pairingRequested = true;
        try {
          const code = await sock.requestPairingCode(pairingPhone);
          const formatted = code?.match(/.{1,4}/g)?.join('-') || code;
          console.log(`\nWhatsApp Pairing Code (enter on phone -> Linked Devices -> Link with phone number): ${formatted}\n`);
        } catch (err) {
          logger.error({ err }, 'Failed to request pairing code; falling back to QR');
          qrcode.generate(qr, { small: true });
        }
      } else if (!pairingPhone) {
        console.log('\nScan this QR from WhatsApp -> Linked Devices -> Link a Device');
        qrcode.generate(qr, { small: true });
      }
    }
    if (connection === 'open') {
      connectionState = 'open';
      reconnectAttempt = 0;
      logger.info('WhatsApp linked and connected');
      authSyncManager?.scheduleSync();
    }
    if (connection === 'close') {
      connectionState = 'closed';
      const code = lastDisconnect?.error?.output?.statusCode;
      logger.warn({ statusCode: code || 'unknown' }, 'WhatsApp connection closed');
      if (code === DisconnectReason.loggedOut) {
        logger.error(
          { authDir: AUTH_DIR },
          'Session logged out. Remove auth directory and pair again.'
        );
        return;
      }
      if (!stopping && !reconnectTimer) {
        const delay = computeBackoffMs(reconnectAttempt);
        reconnectAttempt += 1;
        logger.info({ delayMs: delay, attempt: reconnectAttempt }, 'Scheduling WhatsApp reconnect');
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          startWhatsApp().catch((err) => logger.error({ err }, 'Reconnect failed'));
        }, delay);
      }
    }
  });

  registerMessageHandler(sock, logger);
  return sock;
}

export async function stopWhatsApp() {
  stopping = true;
  connectionState = 'stopping';
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (authSyncManager) {
    await authSyncManager.flushSync();
  }
  if (currentSocket) {
    try {
      currentSocket.ev.removeAllListeners();
      currentSocket.end(undefined);
    } catch {
      // Ignore shutdown errors
    }
    currentSocket = null;
  }
}
