#!/usr/bin/env node
'use strict';

// Transport only. Inspection, argument parsing, elevation and self-tests remain
// in src/disker.py. No dependencies, shell command strings or process groups.
const { spawn } = require('node:child_process');
const { join } = require('node:path');
const { constants } = require('node:os');

if (process.platform !== 'linux') {
  console.error('disker requires Linux.');
  process.exitCode = 2;
} else {
  const script = join(__dirname, '..', 'src', 'disker.py');
  const child = spawn('/usr/bin/python3', ['-I', script, ...process.argv.slice(2)], {
    shell: false,
    stdio: 'inherit',
    detached: false,
  });
  const handlers = new Map();
  let spawnFailure = null;
  let childExited = false;

  function removeHandlers() {
    for (const [signal, handler] of handlers) {
      process.removeListener(signal, handler);
    }
    handlers.clear();
  }

  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
    const handler = () => {
      if (!childExited && child.pid && child.exitCode === null && child.signalCode === null) {
        child.kill(signal);
      }
    };
    handlers.set(signal, handler);
    process.on(signal, handler);
  }

  child.once('error', (error) => {
    if (!child.pid) spawnFailure = error;
    console.error('disker: ' + error.message);
  });
  child.once('exit', () => {
    childExited = true;
    removeHandlers();
  });
  child.once('close', (code, signal) => {
    childExited = true;
    removeHandlers();
    process.exitCode = spawnFailure
      ? (spawnFailure.code === 'ENOENT' ? 127 : 126)
      : (code ?? (128 + (constants.signals[signal] ?? 1)));
  });
}
