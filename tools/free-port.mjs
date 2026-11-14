import net from 'node:net';

export function isPortFree(port, host) {
  return new Promise((resolve) => {
    const probe = net.createServer();
    probe.once('error', () => resolve(false));
    probe.listen(port, host, () => probe.close(() => resolve(true)));
  });
}

export async function pickPort(preferred, host, { attempts = 50, taken = [] } = {}) {
  for (let port = preferred; port < preferred + attempts; port++) {
    if (!taken.includes(port) && await isPortFree(port, host)) return port;
  }
  throw new Error(`No free port from ${preferred} to ${preferred + attempts - 1}`);
}
