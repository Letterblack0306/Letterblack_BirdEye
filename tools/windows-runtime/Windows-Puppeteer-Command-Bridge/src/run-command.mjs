import { spawn } from 'node:child_process';
import { mkdir, writeFile, readFile, stat } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';
import process from 'node:process';

function option(name, fallback = undefined) {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}
function has(name) { return process.argv.includes(name); }
function stamp() { return new Date().toISOString().replaceAll(':', '-').replaceAll('.', '-'); }
function git(cwd, args) {
  return new Promise((resolve) => {
    const child = spawn('git', args, { cwd, windowsHide: true });
    let stdout = '', stderr = '';
    child.stdout.on('data', d => stdout += d);
    child.stderr.on('data', d => stderr += d);
    child.on('error', e => resolve({ code: null, stdout, stderr: e.message }));
    child.on('close', code => resolve({ code, stdout, stderr }));
  });
}

const sep = process.argv.indexOf('--');
if (sep < 0 || !process.argv[sep + 1]) {
  console.error('Usage: npm run run -- --cwd <directory> [--git-diff] [--timeout-ms 120000] -- <executable> [args...]');
  process.exit(2);
}
const cwd = path.resolve(option('--cwd', process.cwd()));
const command = process.argv[sep + 1];
const args = process.argv.slice(sep + 2);
const timeoutMs = Math.max(1000, Math.min(Number(option('--timeout-ms', '120000')), 30 * 60 * 1000));
const artifactRoot = path.resolve(option('--artifacts', 'artifacts'));
const runDir = path.join(artifactRoot, stamp());
await mkdir(runDir, { recursive: true });

const start = new Date();
let stdout = '', stderr = '', timedOut = false;
const child = spawn(command, args, { cwd, windowsHide: true, shell: false, env: process.env });
const timeout = setTimeout(() => {
  timedOut = true;
  child.kill('SIGTERM');
  setTimeout(() => { if (child.exitCode === null) child.kill('SIGKILL'); }, 5000).unref();
}, timeoutMs);
child.stdout.on('data', d => { const s = d.toString(); stdout += s; process.stdout.write(s); });
child.stderr.on('data', d => { const s = d.toString(); stderr += s; process.stderr.write(s); });
const exitCode = await new Promise((resolve) => {
  child.on('error', e => { stderr += `${e.stack ?? e}\n`; resolve( spawnErrorCode() ); });
  child.on('close', code => resolve(code ?? 1));
});
clearTimeout(timeout);
function spawnErrorCode() { return 127; }
const end = new Date();
await writeFile(path.join(runDir, 'stdout.log'), stdout, 'utf8');
await writeFile(path.join(runDir, 'stderr.log'), stderr, 'utf8');

const metadata = {
  startedAt: start.toISOString(), endedAt: end.toISOString(), durationMs: end - start,
  cwd, command, args, timeoutMs, timedOut, exitCode,
  stdoutFile: 'stdout.log', stderrFile: 'stderr.log',
};

const status = await git(cwd, ['status', '--short', '--untracked-files=all']);
if (status.code === 0) {
  metadata.gitStatus = status.stdout;
  await writeFile(path.join(runDir, 'git-status.txt'), status.stdout, 'utf8');

  if (has('--git-diff')) {
    const diff = await git(cwd, ['diff', 'HEAD', '--no-ext-diff', '--binary']);
    if (diff.code === 0) {
      await writeFile(path.join(runDir, 'git-diff.patch'), diff.stdout, 'utf8');
      metadata.gitDiffFile = 'git-diff.patch';
    } else {
      metadata.gitDiffError = diff.stderr;
    }
  }

  const changed = await git(cwd, ['diff', '--name-only', '-z', 'HEAD']);
  const untracked = await git(cwd, ['ls-files', '--others', '--exclude-standard', '-z']);
  const names = new Set([...changed.stdout.split('\0'), ...untracked.stdout.split('\0')].filter(Boolean));
  const hashes = [];
  for (const relative of names) {
    const full = path.resolve(cwd, relative);
    if (!full.startsWith(cwd + path.sep) && full !== cwd) continue;
    try {
      const info = await stat(full);
      if (!info.isFile() || info.size > 100 * 1024 * 1024) continue;
      const bytes = await readFile(full);
      hashes.push({ path: relative, size: info.size, sha256: createHash('sha256').update(bytes).digest('hex') });
    } catch { /* deleted or inaccessible files are represented by Git status/diff */ }
  }
  metadata.changedFileHashes = hashes;
  await writeFile(path.join(runDir, 'sha256.json'), JSON.stringify(hashes, null, 2), 'utf8');
} else {
  metadata.git = { available: false, message: status.stderr || 'Not a Git working tree.' };
}

await writeFile(path.join(runDir, 'result.json'), JSON.stringify(metadata, null, 2), 'utf8');
console.log(`\nResult bundle: ${runDir}`);
console.log(`Exit code: ${exitCode}${timedOut ? ' (timed out)' : ''}`);
process.exitCode = exitCode;
