#!/usr/bin/env node
/* Go Live launcher.
 *
 * Orca's Go Live runs `npm run dev` and opens the first local URL the command
 * prints. The 3D workshop is the surface we want on screen, so its URL is
 * announced before either server starts; the game then runs alongside, on 5180
 * when that port is free, ready for the workshop's "Lancer l'application en
 * temps réel" button. A busy port (another worktree, another session) makes the
 * launcher take the next free one instead of failing.
 */
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { pickPort } from './free-port.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const HOST = '127.0.0.1';
const APP_PORT = String(await pickPort(5180, HOST));
const ATELIER_PORT = String(await pickPort(5201, HOST, { taken: [Number(APP_PORT)] }));
const ATELIER_URL = `http://127.0.0.1:${ATELIER_PORT}/items-3d.html`;

console.log(`Atelier 3D : ${ATELIER_URL}`);
console.log(`Application : http://127.0.0.1:${APP_PORT} (sign in with your .env credentials)`);
if (APP_PORT !== '5180') console.log('Port 5180 occupé : le bouton « Lancer l’application » de l’atelier vise toujours 5180.');
console.log('Ctrl+C pour arrêter les deux serveurs.');

let shuttingDown = false;
const children = [];

function shutdown(signal = 'SIGTERM') {
  if (shuttingDown) return;
  shuttingDown = true;
  for (const child of children) {
    try { child.kill(signal); } catch { /* already gone */ }
  }
  setTimeout(() => process.exit(0), 200).unref();
}

function start(label, args, env) {
  const child = spawn(process.execPath, args, {
    cwd: root,
    env: { ...process.env, ...env },
    stdio: 'inherit'
  });
  child.on('error', error => {
    console.error(`${label} : ${error.message}`);
    shutdown();
  });
  child.on('exit', (code, signal) => {
    if (shuttingDown) return;
    console.error(`${label} s'est arrêté (${signal || code}).`);
    shutdown();
  });
  children.push(child);
}

process.on('SIGINT', () => shutdown('SIGINT'));
process.on('SIGTERM', () => shutdown('SIGTERM'));

start('Application', ['--env-file-if-exists=.env', 'server/server.mjs'], {
  PORT: APP_PORT,
  HOST
});
start('Atelier 3D', ['tools/serve-items-3d.mjs'], {
  PORT: ATELIER_PORT,
  HOST
});
