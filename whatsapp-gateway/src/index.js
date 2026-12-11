import 'dotenv/config';
import { startWhatsApp, stopWhatsApp } from './connection.js';
import { startHealthServer } from './healthServer.js';

if (!process.env.INTERNAL_API_TOKEN) {
  console.error('INTERNAL_API_TOKEN is required');
  process.exit(1);
}

const port = Number(process.env.PORT || 3000);
let healthServer = null;
let stopping = false;

async function shutdown() {
  if (stopping) return;
  stopping = true;
  console.log('Stopping KTU WhatsApp gateway...');
  await stopWhatsApp();
  if (healthServer) {
    await new Promise((resolve) => healthServer.close(resolve));
  }
  process.exit(0);
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, shutdown);
}

(async () => {
  healthServer = await startHealthServer(port, '0.0.0.0');
  console.log(`Gateway HTTP health server listening on 0.0.0.0:${port}`);
  await startWhatsApp();
})().catch((error) => {
  console.error('Gateway startup failed:', error);
  process.exit(1);
});
