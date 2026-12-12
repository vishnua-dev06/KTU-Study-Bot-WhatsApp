import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  fetchLatestWaWebVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys';
import qrcode from 'qrcode-terminal';
import pino from 'pino';
import { clearAuthState, createAuthSyncManager, restoreAuthState } from './authSync.js';
import { getPollMessage, registerMessageHandler } from './messageHandler.js';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });
const AUTH_DIR = process.env.AUTH_DIR || './auth_info_baileys';
const MAX_LOGGED_OUT_RECOVERIES = 3;

let reconnectTimer = null;
let reconnectAttempt = 0;
let loggedOutRecoveryCount = 0;
let handlingClose = false;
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

export async function handleSocketClose({
  code,
  authDir = AUTH_DIR,
  log = logger,
  syncManager = authSyncManager,
  clearFn = clearAuthState,
  startFn = startWhatsApp,
  backoffFn = computeBackoffMs,
} = {}) {
  if (stopping || handlingClose || reconnectTimer) {
    return { scheduled: false, reason: 'already_handling_or_stopping' };
  }
  handlingClose = true;
  try {
    connectionState = 'closed';
    log?.warn({ statusCode: code || 'unknown' }, 'WhatsApp connection closed');

    if (code === DisconnectReason.loggedOut) {
      syncManager?.cancel();
      if (loggedOutRecoveryCount >= MAX_LOGGED_OUT_RECOVERIES) {
        log?.error(
          { attempts: loggedOutRecoveryCount },
          'Max 401 logged-out recovery attempts reached. Stopping reconnect to prevent loop.'
        );
        return { scheduled: false, reason: 'max_logged_out_reached' };
      }
      const cleanup = await clearFn(authDir, log, { syncManager });
      if (!cleanup?.cleared) {
        log?.error(
          { reason: cleanup?.reason },
          'Failed to clear stale auth state after 401; halting reconnect.'
        );
        return { scheduled: false, reason: cleanup?.reason || 'cleanup_failed' };
      }
      loggedOutRecoveryCount += 1;
    }

    const delay = backoffFn(reconnectAttempt);
    reconnectAttempt += 1;
    log?.info({ delayMs: delay, attempt: reconnectAttempt }, 'Scheduling WhatsApp reconnect');
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      startFn().catch((err) => log?.error({ err }, 'Reconnect failed'));
    }, delay);
    return { scheduled: true, delayMs: delay };
  } finally {
    handlingClose = false;
  }
}

export function _resetConnectionStateForTests() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  reconnectAttempt = 0;
  loggedOutRecoveryCount = 0;
  handlingClose = false;
  stopping = false;
  connectionState = 'disconnected';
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
      loggedOutRecoveryCount = 0;
      logger.info('WhatsApp linked and connected');
      authSyncManager?.scheduleSync();
    }
    if (connection === 'close') {
      const code = lastDisconnect?.error?.output?.statusCode;
      await handleSocketClose({ code });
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
