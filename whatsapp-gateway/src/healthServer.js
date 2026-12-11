import http from 'node:http';
import { getConnectionStatus } from './connection.js';

export function createHealthServer(statusProvider = getConnectionStatus) {
  return http.createServer((req, res) => {
    if (req.method === 'GET' && (req.url === '/' || req.url === '/health' || req.url === '/status')) {
      const payload = {
        status: 'ok',
        service: 'ktu-study-bot-whatsapp-gateway',
        whatsapp: statusProvider(),
      };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(payload));
      return;
    }
    res.writeHead(404, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ detail: 'Not Found' }));
  });
}

export function startHealthServer(
  port = Number(process.env.PORT || 3000),
  host = '0.0.0.0',
  statusProvider = getConnectionStatus
) {
  const server = createHealthServer(statusProvider);
  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, host, () => {
      server.off('error', reject);
      resolve(server);
    });
  });
}
