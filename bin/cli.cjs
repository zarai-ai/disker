#!/usr/bin/env node
'use strict';

// Transport only. Inspection, argument parsing, elevation and self-tests remain
// in src/tool.py. No dependencies, shell command strings or process groups.
const { spawn } = require('node:child_process');
const { join } = require('node:path');
const { constants } = require('node:os');

// The generated manifest owns the executable name. Product configuration is
// resolved only by Python; this wrapper does not maintain a second resolver.
let command;
try {
  const manifest = require('../package.json');
  const entries = Object.entries(manifest.bin ?? {});
  if (entries.length !== 1 || !/^[a-z][a-z0-9-]*$/.test(entries[0][0])) {
    throw new Error('package.json must declare exactly one executable');
  }
  command = entries[0][0];
} catch (error) {
  console.error('tool launcher: ' + error.message);
  process.exitCode = 12;
}

if (command && process.platform !== 'linux') {
  console.error(command + ' requires Linux.');
  process.exitCode = 2;
} else if (command) {
  const script = join(__dirname, '..', 'src', 'tool.py');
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
    console.error(command + ': ' + error.message);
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
