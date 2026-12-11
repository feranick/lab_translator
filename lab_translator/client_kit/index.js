#!/usr/bin/env node
// labt-client in Node: the same client as lab_translator/client.py, with no packages, so users need no Python. One
// client for every instrument (ls6t's Raman, phnt's Phenom, dsxt's DSX). The merge of ls6t's and phnt's Node clients
// (phnt's, the later, with both's field fixes).
//   * Built by lab_translator.build_client (python -m lab_translator.build_client): for any instrument (labt's own
//     release) or for one instrument (each translator's release, --tool dsxt: its name, title and tool list put in,
//     its entry by default, its program named labt-client-dsxt so instruments' installs never overwrite each other).
//   * Claude desktop: built as labt-client.mcpb / labt-client-<tool>.mcpb (it runs under Claude's own Node).
//   * Other chat apps (ChatGPT / Codex, Gemini CLI, Cursor, Claude Code, LM Studio, Bionic): built as
//     one program (labt-client.exe, labt-client) or one script (labt-client.js), which also installs itself:
//     `labt-client install --name dsxt` adds an entry `dsxt` to every chat app found.
//   * One entry per instrument (`--name NAME`): its own folder ~/.labt-client/NAME (LABT_CLIENT_DIR), its own token
//     and pins, the tools of that instrument; two instruments' tools never mix.
//   * pair(address, code, fingerprint): connects, checks the PC's certificate against the fingerprint digits BEFORE
//     anything is sent (the code goes to the PC on the screen, not to whoever answers), then sends the code; keeps the
//     session token. check_connection(address): the certificate check without a code.
//   * After pairing it lists and forwards the PC's tools (a new tool needs no new client). Before pairing it lists the
//     last list it saw, with the list built in for that instrument (the translator's client_tools/<tool>.json); they
//     answer "pair first".
//   * The token while the session lasts (dropped on any 401) and each address's certificate fingerprint (a later
//     change is refused). A computer that paired with ls6t's or phnt's own client keeps its pins.
//   * Plain messages: not an address, this computer, unreachable, the name not found (DNS), a silent PC once paired
//     (the session has probably ended), a session of a newer labt.
//   * `labt-client check ADDRESS`: the certificate check from a terminal.
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const net = require('net');
const os = require('os');
const path = require('path');
const readline = require('readline');
const tls = require('tls');

const PROTOCOL = '2025-06-18';
const LABT_PROTOCOL = (() => {                 // the client <-> session wire
  const v = '__LABT_PROTOCOL__';
  if (!v.startsWith('__')) return Number(v);
  try {
    const t = fs.readFileSync(path.join(__dirname, '..', '__init__.py'), 'utf8');
    return Number((t.match(/PROTOCOL\s*=\s*(\d+)/) || [])[1] || 1);
  } catch (e) { return 1; }
})();
// the instrument this program was built for (python -m lab_translator.build_client --tool): {tool, title, release};
// null for the entry for any instrument
const BUILT = /*__LABT_INSTRUMENT__*/null;
const LABT_RELEASE = 'https://github.com/feranick/lab_translator/releases/latest';
const RELEASE = (BUILT && BUILT.release) || LABT_RELEASE;
const TIMEOUT_S = 70;          // a call, once connected (the PC's tools wait up to 40 s)
const CONNECT_S = 10;          // the connection itself (an ended session's port is silent: the firewall drops it)
const VERSION = (() => {
  const v = '__LABT_VERSION__';                 // filled in by lab_translator.build_client
  if (!v.startsWith('__')) return v;
  try {                                         // the source tree (tests)
    const t = fs.readFileSync(path.join(__dirname, '..', '__init__.py'), 'utf8');
    return (t.match(/__version__\s*=\s*["']([^"']+)/) || [])[1] || 'dev';
  } catch (e) { return 'dev'; }
})();

const INSTRUCTIONS = `labt-client: the chat's link to an instrument at a shared facility (a Raman, an SEM, a digital
microscope...), through a session the person starts at the instrument's PC with their own account. Its window shows a
line: the PC's address, a one-time code and fingerprint digits. Call pair with those three exactly as the person
typed them; never guess, reuse or invent a code. If pairing fails, check_connection (the address only) says whether
the PC answers and shows its fingerprint. The PC's tools are listed before pairing too: they answer "pair first" until
then; after pairing, study_format first. A question waiting (study_status awaiting_confirmation): show it word for
word; confirm only with the person's own answer. A refusal that ends "ask the instrument's admin": tell the person so,
never try to get round it.`;
const PROXY_INSTRUCTIONS = `This entry keeps a pairing with each instrument paired (pair adds one; pairing again with
an instrument replaces only its own), so one chat can use several. A tool given a request (study_status, confirm,
cancel, get_image...) goes to the instrument that started that request, or to its optional instrument; with several
paired, a request this client did not start is refused until its instrument is given. Other tools
listed under their own names go to the instrument whose tools this chat app listed when it started. For another
paired instrument, or when an instrument's
tools are not listed by name, use instrument_tools (instrument: which one) to see its tools and call (tool,
arguments, instrument) to run them: no restart and no new pairing is needed. Say which instrument each request is
for; with several paired, always give call's instrument.`;

const PAIR_TOOL = {
  name: 'pair', description: (
    "Connects this chat to a session the person started at the instrument's PC ('<tool> session'). Give the three " +
    'parts of the line the session window shows, as the person typed them: address (e.g. dsx-pc.example.edu:8873), ' +
    'code (e.g. K7QM-3XRA) and fingerprint (e.g. 9591-194B-40A5-66F9). The certificate is checked against the ' +
    'fingerprint before the code is sent. Only with the person\'s own line; never guess a code.'),
  inputSchema: {
    type: 'object', properties: { address: { type: 'string' }, code: { type: 'string' }, fingerprint: { type: 'string' } },
    required: ['address', 'code', 'fingerprint'],
  },
};
const CHECK_TOOL = {
  name: 'check_connection', description: (
    "Checks the connection to the instrument's PC without pairing and without a code: reads the PC's certificate " +
    'fingerprint (the person compares it with the third part of the session window\'s line) and shows that a wrong ' +
    'fingerprint is refused before anything is sent. address: the first part of the line (e.g. ' +
    'dsx-pc.example.edu:8873). Use it when pairing fails, or when the person asks to check the connection.'),
  inputSchema: { type: 'object', properties: { address: { type: 'string' } }, required: ['address'] },
};
const INSTRUMENT_TOOLS_TOOL = {
  name: 'instrument_tools', description: (
    "A paired instrument's own tools, as its session serves them now (name, description, inputSchema), and every " +
    'instrument paired. instrument: which one (its tool name, e.g. dsxt, phnt, ls6t; default the one paired last). ' +
    'Use it for an instrument whose tools are not listed under their own names (this chat app read its tools when ' +
    'it started). name: one tool only. Then run them with call.'),
  inputSchema: { type: 'object', properties: { name: { type: 'string' }, instrument: { type: 'string' } } },
};
const CALL_TOOL = {
  name: 'call', description: (
    "Runs one of a paired instrument's tools (instrument_tools lists them): tool, its name (e.g. study_format, " +
    "run_studies); arguments, an object as that tool's inputSchema says; instrument, which paired instrument (e.g. " +
    'dsxt, phnt, ls6t; default the one paired last: give it whenever several are paired). The same as calling the ' +
    "tool by its name, with the same checks and limits on that instrument's PC."),
  inputSchema: {
    type: 'object', properties: { tool: { type: 'string' }, arguments: { type: 'object', additionalProperties: true },
      instrument: { type: 'string' } },
    required: ['tool'],
  },
};
// 2026-12-10: the PC's tools reached without a restart (instrument_tools, call) when the app listed another
// instrument's; not in an instrument's own build (its tools are built in, and it pairs with no other)
const PROXY = !BUILT;
const LOCAL_TOOLS = PROXY ? [PAIR_TOOL, CHECK_TOOL, INSTRUMENT_TOOLS_TOOL, CALL_TOOL] : [PAIR_TOOL, CHECK_TOOL];
const LOCAL_NAMES = new Set([undefined, null, '', 'pair', 'check_connection', 'instrument_tools', 'call']);
// the PC's tool list built into the client ({tool: [tools]}, put in by lab_translator.build_client); in the source
// tree, labt's own client_tools/ (the instruments labt still builds for, until their translators release their own)
const EMBEDDED_TOOLS = /*__LABT_TOOLS__*/null;
const SHIPPED_DIR = path.join(__dirname, '..', 'client_tools');
const OLD_CLIENTS = ['ls6t', 'phnt'];                    // their own clients' folders: ~/.ls6t-client, ~/.phnt-client

// -- one entry per instrument (2026.12.04.11): `--instance NAME` (the entry's own name, written by install --name)
// keeps that entry's session and pins in ~/.labt-client/NAME, so two instruments' entries never share a session
let INSTANCE = BUILT ? BUILT.tool : null;
const ENTRY_DEFAULT = BUILT ? BUILT.tool : 'labt';
const PROGRAM = BUILT ? `labt-client-${BUILT.tool}` : 'labt-client';   // its installed name: one per instrument
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/;

function checkName(n) {
  if (!NAME_RE.test(String(n || ''))) {
    throw new Error(`entry name ${JSON.stringify(n)}: 1-32 letters, digits, - and _ (the instrument: dsxt, phnt, ls6t, phnt-pure...)`);
  }
  return n;
}

// -- the data folder (user-only)
function dataDir() {
  const base = process.env.LABT_CLIENT_DIR;
  const d = base || path.join(os.homedir(), '.labt-client', INSTANCE || 'default');
  const isNew = !fs.existsSync(d);
  fs.mkdirSync(d, { recursive: true, mode: 0o700 });
  try { fs.chmodSync(d, 0o700); } catch (e) { /* Windows: the home folder is the user's own */ }
  if (isNew && !base) adoptOldPins(d);
  return d;
}

function adoptOldPins(d) {
  // the pins of ls6t's or phnt's own client (the certificates this computer checked) kept; tokens are not carried
  const olds = [];
  if (OLD_CLIENTS.includes(INSTANCE)) olds.push(path.join(os.homedir(), `.${INSTANCE}-client`, 'pins.json'));
  if (INSTANCE) for (const t of OLD_CLIENTS) olds.push(path.join(os.homedir(), `.${t}-client`, INSTANCE, 'pins.json'));
  for (const src of olds) {
    if (fs.existsSync(src)) {
      try { fs.copyFileSync(src, path.join(d, 'pins.json')); fs.chmodSync(path.join(d, 'pins.json'), 0o600); } catch (e) { /* kept as is */ }
      return;
    }
  }
}

function load(name) {
  try {
    const v = JSON.parse(fs.readFileSync(path.join(dataDir(), name), 'utf8'));
    return v && typeof v === 'object' ? v : {};
  } catch (e) { return {}; }
}

function save(name, data) {
  const p = path.join(dataDir(), name);
  const tmp = `${p}.${process.pid}.tmp`;          // the Python client may share this folder
  fs.writeFileSync(tmp, JSON.stringify(data, null, 1), { encoding: 'utf8', mode: 0o600 });
  fs.renameSync(tmp, p);
}

// -- the pairings (2026-12-10): one per instrument in the entry for any instrument, so one chat uses several at once
// session.json: {sessions: {tool: {address, token, user, tool, instrument_name}}, current: the one paired last,
// listed: the one whose tools the chat app listed (its tools by name go there)}; before: one {address, token, ...}
function readBook() {
  const raw = load('session.json');
  const owners = raw && raw.requests && typeof raw.requests === 'object' && !Array.isArray(raw.requests) ? raw.requests : {};
  if (raw && raw.sessions && typeof raw.sessions === 'object') {
    return { sessions: raw.sessions, current: raw.current || null, listed: raw.listed || null, requests: owners };
  }
  const k = keyOf(raw.tool);
  return { sessions: k && (raw.address || raw.tool) ? { [k]: raw } : {}, current: k, listed: k, requests: {} };
}

// 2026-12-10, at the DSX: the chat's "yes" to the DSX's go-ahead went to the Phenom (confirm by name: the instrument whose
// tools the app listed). A request's tools follow the instrument that started it: labt-client learns each request's
// owner (from the instrument's answers and the calls that named it) and keeps it in session.json (requests).
const REQUESTS_KEPT = 200;
const INSTRUMENT_ARG = { type: 'string', description: 'Optional: the paired instrument this request belongs to (its ' +
  'tool name, e.g. dsxt). Leave it out: labt-client sends the call to the instrument that started the request.' };

function answerOf(result) {
  // a tools/call result's JSON text, if an answer and not a refusal (an error, or ok: false: a request another
  // instrument does not know is answered so, and must not make it that request's owner)
  if (!result || typeof result !== 'object' || result.isError) return null;
  try {
    const obj = JSON.parse(result.content[0].text);
    return obj && typeof obj === 'object' && !Array.isArray(obj) && obj.ok !== false ? obj : null;
  } catch (e) { return null; }
}

function withInstrumentArg(tools) {
  // the tools that take a request also take `instrument` (labt-client's routing; never sent to the PC)
  return tools.map((t) => {
    const props = ((t && t.inputSchema) || {}).properties || {};
    if (!('request' in props) || 'instrument' in props) return t;
    return { ...t, inputSchema: { ...t.inputSchema, properties: { ...props, instrument: INSTRUMENT_ARG } } };
  });
}

function keyOf(tool) { return tool ? String(tool).toLowerCase() : null; }
function bookTool(b) { return b.listed || b.current || null; }

function knownTools() {
  // the PC's tools as last listed, with the ones shipped for this instrument the last list did not have (ls6t T9.55)
  const out = [];
  const tool = String(bookTool(readBook()) || INSTANCE || '').split('-')[0];
  const lists = [path.join(dataDir(), 'tools.json')];
  if (tool) lists.push(EMBEDDED_TOOLS ? (EMBEDDED_TOOLS[tool] || []) : path.join(SHIPPED_DIR, `${tool}.json`));
  for (const p of lists) {
    let t = p;
    if (typeof p === 'string') {
      try { t = JSON.parse(fs.readFileSync(p, 'utf8')); } catch (e) { continue; }
    }
    if (!Array.isArray(t)) continue;
    const have = new Set(out.map((x) => x.name));
    for (const x of t) {
      if (x && typeof x === 'object' && !LOCAL_NAMES.has(x.name) && !have.has(x.name)) out.push(x);
    }
  }
  return out;
}

// -- text helpers (as client.py)
function errText(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) return '';
  const e = body.error;
  if (e && typeof e === 'object') return String(e.message || '');
  return e ? String(e) : '';
}

function refusal(address, status, body) {
  const why = errText(body);
  if (/^no \w+ session runs/.test(why)) return `${address}: ${why}`;
  if (status === 401 && why.startsWith('no session')) {
    return `${address} answered, but no session runs there (its network panel answered): start the session at ` +
      'the instrument (close the network panel first: they share the port)';
  }
  return why ? `${address} refused (HTTP ${status}): ${why}` : `unexpected answer from ${address} (HTTP ${status})`;
}

function hex(s) { return String(s || '').toUpperCase().replace(/[^0-9A-F]/g, ''); }

function fmtFp(fp) { return (hex(fp).slice(0, 16).match(/.{1,4}/g) || []).join('-'); }

function split(address) {
  let a = String(address || '').trim();
  for (const pre of ['https://', 'http://']) if (a.toLowerCase().startsWith(pre)) a = a.slice(pre.length);
  a = a.split('/')[0];
  let host = a; let port = 443;
  if (a.startsWith('[')) {
    const i = a.indexOf(']');
    host = a.slice(1, i < 0 ? undefined : i);
    const rest = i < 0 ? '' : a.slice(i + 1);
    if (rest.startsWith(':')) port = Number(rest.slice(1));
  } else if ((a.match(/:/g) || []).length === 1) {
    [host, port] = [a.split(':')[0], Number(a.split(':')[1])];
  }
  if (!host || !Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Unreachable(`${address}: not an address; give the first part of the line, e.g. dsx-pc.example.edu:8873`);
  }
  return [host, port];
}

function pinKey(address) {
  // host:port, lower case, whatever scheme or path was typed (audit, 3 Dec)
  try {
    const [h, p] = split(address);
    return `${h.toLowerCase()}:${p}`;
  } catch (e) { return String(address || '').trim().toLowerCase(); }
}

// an instrument's entry pairs only with that instrument (2026-12-09: a Phenom entry paired with the DSX)
function sameInstrument(entry, tool) {
  entry = String(entry).toLowerCase(); tool = String(tool).toLowerCase();
  return entry === tool || entry.startsWith(tool + '-');
}

function wrongInstrument(entry, inst) {
  const t = inst.tool;
  return `this is labt-client's ${entry} entry, and the line is for ${inst.title || t} (${t}): the code was NOT sent. ` +
    `Use ${t}'s own entry (labt-client-${t}.mcpb in Claude desktop, from ${t}'s releases; elsewhere its setup or ` +
    `one-line installer), or labt's entry for any instrument (labt-client.mcpb, from ${LABT_RELEASE})`;
}

// the entry for any instrument (no --name) paired with another instrument than its last (or its first): chat apps read
// a server's tools when they start (Claude desktop ignores list_changed): the new instrument's tools after a restart
function restartNote(before, now, name, others = []) {
  if (INSTANCE || !now || (before && String(before).toLowerCase() === String(now).toLowerCase())) return null;
  return `Paired with ${name || now} (${now}). This chat app may still show ` +
    (before ? `the tools of another instrument (${before}): those names go to ${before}` : 'only pair and check_connection') +
    `: use instrument_tools to see ${now}'s tools and call to run them (call with tool, arguments and instrument ` +
    `"${now}"); no restart is needed.` + (others.length ? ` Still paired: ${others.join(', ')}: give call's instrument ` +
    'for each request.' : '') + ' The tools appear under their own names after the chat app\'s next restart.';
}

class Unreachable extends Error {
  constructor(message, cause) { super(message); this.cause = cause; }
  get dns() { return !!this.cause && ['ENOTFOUND', 'EAI_AGAIN', 'EAI_NONAME', 'EAI_FAIL'].includes(this.cause.code); }
}

class Mismatch extends Error {}   // the PC's certificate is not the one the line (or an earlier pairing) names

function isLoopback(host) {
  const h = String(host || '').toLowerCase();
  return h === 'localhost' || h === '::1' || h.startsWith('127.');
}

function unreachable(address, host, port, e) {
  // this computer itself: the campus/VPN hint would mislead (Nicola's chat, 2026-12-03)
  if (isLoopback(host)) {
    return `nothing answers at ${address}, which is this computer, not the instrument's PC: give the first part of the ` +
      `line in the session window (e.g. dsx-pc.example.edu:8873) (${why(e)})`;
  }
  return `cannot reach the instrument's PC at ${address}: on campus or VPN? Is its session running there? (${why(e)})`;
}

function why(e) { return e && (e.code ? `${e.code}: ${e.message}` : e.message) || String(e); }

// -- HTTPS with a pinned certificate
function connect(address, timeoutS = TIMEOUT_S) {
  // {sock, fp}: TLS only, nothing sent yet
  const [host, port] = split(address);
  return new Promise((resolve, reject) => {
    let done = false;
    const fail = (e) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      sock.destroy();
      reject(new Unreachable(unreachable(address, host, port, e), e));
    };
    const opts = { host, port, rejectUnauthorized: false };   // self-signed: the fingerprint is the check
    if (!net.isIP(host)) opts.servername = host;
    const sock = tls.connect(opts);
    const timer = setTimeout(() => fail(Object.assign(new Error('timed out'), { code: 'ETIMEDOUT' })),
      Math.min(CONNECT_S, timeoutS) * 1000);
    sock.once('error', fail);
    sock.once('secureConnect', () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      sock.removeListener('error', fail);
      const cert = sock.getPeerCertificate(true);
      if (!cert || !cert.raw) {
        sock.destroy();
        reject(new Unreachable(`cannot reach the instrument's PC at ${address}: it sent no certificate`));
        return;
      }
      resolve({ sock, fp: crypto.createHash('sha256').update(cert.raw).digest('hex').toUpperCase() });
    });
  });
}

class Client {
  constructor() {
    this.book = readBook();                // the pairings: one per instrument (readBook)
    this.pins = load('pins.json');       // {address: fingerprint (64 hex)}
    this.mid = 0;
  }

  async check(address) {
    // the PC's fingerprint, then the same connection with a wrong one, which must be refused before anything is sent
    let fp;
    try {
      const c = await connect(address, 15);
      fp = c.fp;
      c.sock.destroy();
    } catch (e) {
      return { ok: false, error: e.message };
    }
    const wrong = (fp[0] !== '0' ? '0' : '1') + fp.slice(1, 16);
    let sent = true;
    try {
      await this.post(address, { jsonrpc: '2.0', id: 0, method: 'ping' }, null, wrong);
    } catch (e) {
      if (e instanceof Mismatch) sent = false;
      else return { ok: false, error: e.message };
    }
    const pinned = this.pins[pinKey(address)] || this.pins[String(address).toLowerCase()];
    return {
      ok: !sent, address, fingerprint: fmtFp(fp),
      compare: 'the same 16 digits as the third part of the line in the session window',
      wrong_fingerprint_tried: fmtFp(wrong),
      wrong_fingerprint_refused: !sent,
      sent_with_the_wrong_fingerprint: sent ? 'something (a fault: report it)' : 'nothing',
      pinned_here: pinned ? pinned === fp : null,
    };
  }

  async post(address, msg, token, expectFp = null) {
    const { sock, fp } = await connect(address);
    const [host, port] = split(address);
    const key = String(address).toLowerCase();
    const pinned = this.pins[pinKey(address)] || this.pins[key];
    if (expectFp !== null) {
      if (hex(expectFp).length < 16 || !fp.startsWith(hex(expectFp))) {
        sock.destroy();
        throw new Mismatch(`the certificate of ${address} does not match the fingerprint digits ${expectFp}: the code ` +
          'was NOT sent. Check the address and the line in the session window');
      }
    } else if (pinned && pinned !== fp) {
      sock.destroy();
      throw new Mismatch(`the certificate of ${address} changed since this computer last paired with it: refused. ` +
        'If the PC\'s certificate was renewed, pair again with the line from the session window');
    }
    const h = host.includes(':') ? `[${host}]` : host;
    const body = Buffer.from(JSON.stringify(msg), 'utf8');
    const headers = {
      Host: port !== 443 ? `${h}:${port}` : h, 'Content-Type': 'application/json',
      Accept: 'application/json, text/event-stream', 'Content-Length': body.length, Connection: 'close',
    };
    if (token) headers.Authorization = `Bearer ${token}`;
    const [status, raw] = await new Promise((resolve, reject) => {
      const bad = (e) => {
        sock.destroy();
        reject(new Unreachable(`cannot reach the instrument's PC at ${address}: on campus or VPN? (${why(e)})`, e));
      };
      const req = http.request({ method: 'POST', path: '/mcp', headers, createConnection: () => sock }, (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => { sock.destroy(); resolve([res.statusCode, Buffer.concat(chunks)]); });
        res.on('error', bad);
      });
      req.setTimeout(TIMEOUT_S * 1000, () => req.destroy(Object.assign(new Error('timed out'), { code: 'ETIMEDOUT' })));
      req.on('error', bad);
      req.end(body);
    });
    let parsed;
    try {
      parsed = raw.length ? JSON.parse(raw.toString('utf8')) : {};
    } catch (e) {
      parsed = { error: { message: raw.slice(0, 300).toString('utf8') } };
    }
    if (expectFp !== null && status === 200) {
      delete this.pins[key];
      this.pins[pinKey(address)] = fp;
      save('pins.json', this.pins);
    }
    return [status, parsed];
  }

  rpc(address, method, params, token, expectFp = null) {
    this.mid += 1;
    return this.post(address, { jsonrpc: '2.0', id: this.mid, method, params }, token, expectFp);
  }

  // -- what the chat app sees
  sess(key) { return this.book.sessions[key] || {}; }
  paired(key) {
    if (key === undefined) return Object.keys(this.book.sessions).some((k) => this.paired(k));
    const x = this.sess(key);
    return !!(x.address && x.token);
  }
  get state() { return this.sess(this.book.current); }   // the instrument paired last

  saveBook() { save('session.json', this.book); }

  drop(key) {
    const x = this.sess(key);                     // the instrument stays known: its shipped tools are listed
    const keep = {};
    for (const k of ['tool', 'instrument_name']) if (x[k]) keep[k] = x[k];
    if (key) this.book.sessions[key] = keep;
    this.saveBook();
  }

  pairedList() {
    return Object.keys(this.book.sessions).filter((k) => this.paired(k)).map((k) => ({
      instrument: k, name: this.sess(k).instrument_name, address: this.sess(k).address }));
  }

  // which pairing: an instrument's tool name, its name or its PC's address; none: the one paired last
  resolve(which) {
    if (which === undefined || which === null || which === '') return { key: this.book.current };
    const w = String(which).toLowerCase();
    for (const k of Object.keys(this.book.sessions)) {
      const x = this.sess(k);
      if (k === w || String(x.instrument_name || '').toLowerCase() === w || String(x.address || '') === w) return { key: k };
    }
    const have = this.pairedList().map((x) => x.instrument);
    return { error: `instrument ${which}: not paired` + (have.length ? ` (paired: ${have.join(', ')})` : '') };
  }

  async tools() {
    // pair + the PC's tools (the instrument paired last: the app lists them, and its tools by name go there);
    // unpaired or unreachable: the tools last seen (they answer "pair first")
    const key = this.book.current;
    if (this.book.listed !== key) { this.book.listed = key; this.saveBook(); }
    if (!this.paired(key)) return LOCAL_TOOLS.concat(withInstrumentArg(knownTools()));
    let st; let body;
    try {
      [st, body] = await this.rpc(this.sess(key).address, 'tools/list', {}, this.sess(key).token);
    } catch (e) {
      return LOCAL_TOOLS.concat(withInstrumentArg(knownTools()));
    }
    if (st === 401) {
      this.drop(key);
      return LOCAL_TOOLS.concat(withInstrumentArg(knownTools()));
    }
    const remote = (((body || {}).result || {}).tools || []).filter((t) => t && !LOCAL_NAMES.has(t.name));
    if (remote.length) {
      try { save('tools.json', remote); } catch (e) { /* only a cache */ }
    }
    return LOCAL_TOOLS.concat(withInstrumentArg(remote.length ? remote : knownTools()));
  }

  async instrumentTools(name, which) {
    // a paired instrument's tools now, for call (2026-12-10)
    const r = this.resolve(which);
    if (r.error) return text({ ok: false, error: r.error }, true);
    const x = this.sess(r.key);
    if (!this.paired(r.key)) return text({ ok: false, error: `${r.key || 'no instrument'}: not paired: pair first` }, true);
    let st; let body;
    try {
      [st, body] = await this.rpc(x.address, 'tools/list', {}, x.token);
    } catch (e) {
      if (e instanceof Unreachable || e instanceof Mismatch) {
        return text({ ok: false, error: `the instrument's PC does not answer (${e.message}): pair again with the line ` +
          'from a new session' }, true);
      }
      throw e;
    }
    if (st === 401) {
      this.drop(r.key);
      return text({ ok: false, error: `the session with ${r.key} ended: pair again` }, true);
    }
    let tools = (((body || {}).result || {}).tools || []).filter((t) => t && !LOCAL_NAMES.has(t.name));
    if (name) {
      tools = tools.filter((t) => t.name === name);
      if (!tools.length) return text({ ok: false, error: `${name}: not one of ${r.key}'s tools` }, true);
    }
    return text({ ok: true, instrument: r.key, instrument_name: x.instrument_name, tools,
      paired: this.pairedList(), run_with: `call {tool, arguments, instrument: "${r.key}"}` }, false);
  }

  async whichInstrument(address, fingerprint) {
    // the session's instrument, asked before any code is sent (initialize needs none); {} when it does not say
    const [, body] = await this.rpc(address, 'initialize', { protocolVersion: '2025-06-18' }, null, fingerprint);
    const info = (body && body.result && body.result.serverInfo) || {};
    const name = String(info.name || '');
    return name.endsWith('-session') ? { tool: name.slice(0, -'-session'.length), title: info.title } : {};
  }

  async pair(address, code, fingerprint) {
    if (hex(fingerprint).length < 16) {
      return { ok: false, error: 'the fingerprint is the third part of the line: 16 hex digits' };
    }
    if (INSTANCE) {
      let inst;
      try {
        inst = await this.whichInstrument(address, fingerprint);
      } catch (e) {
        if (e instanceof Unreachable || e instanceof Mismatch) return { ok: false, error: e.message };
        throw e;
      }
      if (inst.tool && !sameInstrument(INSTANCE, inst.tool)) return { ok: false, error: wrongInstrument(INSTANCE, inst) };
    }
    let st; let body;
    try {
      [st, body] = await this.rpc(address, 'tools/call', { name: 'pair', arguments: { code } }, null, fingerprint);
    } catch (e) {
      if (e instanceof Unreachable || e instanceof Mismatch) return { ok: false, error: e.message };
      throw e;
    }
    let txt;
    try {
      txt = body.result.content[0].text;
      if (typeof txt !== 'string') throw new Error('no text');
    } catch (e) {
      return { ok: false, error: refusal(address, st, body) };
    }
    let out;
    try {
      out = JSON.parse(txt);
    } catch (e) {
      out = { ok: false, error: txt };            // the PC's sentence (a wrong or used code, an ended session)
    }
    if (!out || typeof out !== 'object' || Array.isArray(out)) out = { ok: false, error: String(out) };
    if (out.ok && Number.isInteger(out.protocol) && out.protocol > LABT_PROTOCOL) {
      return { ok: false, error: `the instrument's session speaks a newer labt (protocol ${out.protocol}; this client ` +
        `${LABT_PROTOCOL}): update labt-client from ${RELEASE}` };
    }
    if (out && out.ok && INSTANCE && out.tool && !sameInstrument(INSTANCE, out.tool)) {
      return { ok: false, error: wrongInstrument(INSTANCE, { tool: out.tool, title: out.instrument_name }) };
    }
    if (out && out.ok && out.token) {
      const key = keyOf(out.tool) || String(address).toLowerCase();
      const entry = { address: String(address).toLowerCase(), token: out.token, user: out.user, tool: out.tool,
        instrument_name: out.instrument_name };
      // the entry for any instrument keeps every instrument's pairing; an instrument's own entry has one
      const multi = PROXY && !INSTANCE;
      if (!multi) this.book.sessions = {};
      this.book.sessions[key] = entry;
      this.book.current = key;
      const others = this.pairedList().map((x) => x.instrument).filter((k) => k !== key);
      const note = restartNote(this.book.listed, out.tool, out.instrument_name, others);
      if (note) { out.tools_through_call = true; out.note = note; }
      this.saveBook();
      delete out.token;
      out.paired_with = address;
      if (multi) out.paired = this.pairedList();
    }
    return out;
  }

  async call(name, args) {
    // a tools/call result for the app
    if (name === 'pair') {
      const out = await this.pair(args.address || '', args.code || '', args.fingerprint || '');
      return text(out, !out.ok);
    }
    if (name === 'check_connection') {
      const out = await this.check(args.address || '');
      return text(out, !out.ok);
    }
    if (!this.paired()) {
      return text({ ok: false, error: "pair first: start its session at the instrument's PC and give me the line it shows" },
        true);
    }
    if (PROXY && name === 'instrument_tools') return this.instrumentTools(args.name, args.instrument);
    if (PROXY && name === 'call') {
      let a = args.arguments === undefined || args.arguments === null ? {} : args.arguments;
      if (typeof a === 'string') {
        try { a = a.trim() ? JSON.parse(a) : {}; } catch (e) {
          return text({ ok: false, error: 'arguments: an object (or its JSON text)' }, true);
        }
      }
      if (!a || typeof a !== 'object' || Array.isArray(a)) {
        return text({ ok: false, error: "arguments: an object, as the tool's inputSchema says" }, true);
      }
      if (!args.tool || ['call', 'instrument_tools'].includes(args.tool)) {
        return text({ ok: false, error: "tool: the name of one of the instrument's tools (instrument_tools lists them)" },
          true);
      }
      if ((args.instrument === undefined || args.instrument === null || args.instrument === '') && 'request' in a) {
        const r = this.route(a);                                         // the request's own instrument, or refused
        if (r.error) return text({ ok: false, error: r.error }, true);
        if (r.key) return this.forward(r.key, String(args.tool), a);
      }
      const r = this.resolve(args.instrument);
      if (r.error) return text({ ok: false, error: r.error }, true);
      return this.forward(r.key, String(args.tool), a);
    }
    // a tool by its own name. With a request: its instrument (named, else the one that started it); else the
    // instrument whose tools the app listed (its inputs are that one's), if still paired
    if (args && typeof args === 'object' && 'request' in args) {
      const a = { ...args };
      delete a.instrument;
      if (args.instrument !== undefined && args.instrument !== null && args.instrument !== '') {
        const r = this.resolve(args.instrument);
        if (r.error) return text({ ok: false, error: r.error }, true);
        return this.forward(r.key, name, a);
      }
      const r = this.route(a);
      if (r.error) return text({ ok: false, error: r.error }, true);
      if (r.key) return this.forward(r.key, name, a);
      args = a;
    }
    const key = this.paired(this.book.listed) ? this.book.listed : this.book.current;
    return this.forward(key, name, args);
  }

  route(args) {
    // {key} or {error} for a call naming a request, without an instrument: its owner; not known here and several
    // instruments paired: refused, sent nowhere (2026-12-10: a request id belongs to one instrument; the default one
    // would answer for another's request); not known and one paired: that one
    const own = this.owner(args);
    if (own) return { key: own };
    const have = this.pairedList().map((x) => x.instrument);
    if (have.length > 1) {
      return { error: `several instruments are paired (${have.join(', ')}) and request ${args.request} was not started ` +
        `through this client: say which instrument it belongs to (instrument: ${have.join(' or ')}), or use that ` +
        "instrument's own tool" };
    }
    return have.length ? { key: have[0] } : {};
  }

  owner(args) {
    // the instrument that started the request these arguments name (null: not known here)
    const r = args && typeof args === 'object' ? args.request : undefined;
    return typeof r === 'string' && this.book.requests ? (this.book.requests[r] || null) : null;
  }

  own(key, ...requests) {
    // remember which instrument these requests belong to (the newest REQUESTS_KEPT)
    if (!this.book.requests) this.book.requests = {};
    const owners = this.book.requests;
    let changed = false;
    for (const r of requests) {
      if (typeof r === 'string' && r && owners[r] !== key) { delete owners[r]; owners[r] = key; changed = true; }
    }
    const keys = Object.keys(owners);
    for (let i = 0; i < keys.length - REQUESTS_KEPT; i++) delete owners[keys[i]];
    if (changed) this.saveBook();
  }

  async forward(key, name, args) {
    if (!this.paired(key)) {
      return text({ ok: false, error: `${key || 'the instrument'}: not paired (its session ended): pair again with the ` +
        'line from a new session' + (this.pairedList().length ? `; paired now: ${this.pairedList().map((x) =>
          x.instrument).join(', ')} (call with instrument)` : '') }, true);
    }
    let st; let body;
    const addr = this.sess(key).address;
    try {
      [st, body] = await this.rpc(addr, 'tools/call', { name, arguments: args }, this.sess(key).token);
    } catch (e) {
      if (e instanceof Mismatch) return text({ ok: false, error: e.message }, true);
      if (!(e instanceof Unreachable)) throw e;
      if (e.dns) {
        // the PC's name does not resolve: the network, not the session (T9.53)
        return text({ ok: false, error: `cannot find the instrument's PC's name (${addr}): this computer is not on the ` +
          `campus network or VPN, or its DNS fails; the session may still be running (${why(e.cause)})` }, true);
      }
      // paired, and the PC is silent: most often the session ended, which closes its port (T9.46)
      return text({ ok: false, error: `the instrument's PC at ${addr} does not answer: the session has probably ended (at ` +
        'the instrument, or from the admin page): pair again with the line from a new session. If no session was ' +
        `ended: on campus or VPN? (${why(e.cause || e)})` }, true);
    }
    if (st === 401) {
      const w = errText(body);
      this.drop(key);
      return text({ ok: false, error: w.startsWith('no session') ? refusal(addr, st, body)
        : (w || 'the session ended: pair again') }, true);
    }
    if (body && body.error !== undefined) return text({ ok: false, error: errText(body) || `HTTP ${st}` }, true);
    const res = body && body.result;
    const ans = answerOf(res);
    if (ans) this.own(key, ans.request, args && typeof args === 'object' ? args.request : undefined);
    return res || text({ ok: false, error: `HTTP ${st}` }, true);
  }
}

// -- install / uninstall / status: the client adds itself to the person's chat apps (2026.12.03.16)
//
// One file (this script, or the same script built into a single executable: no Node needed) is the MCP server and
// its own installer. `install` copies it to ~/.labt-client/bin (unless it is there already, or --no-copy: the Windows
// installer keeps it in Program Files) and adds an entry (`labt`, or --name's) to each chat app found: Codex / ChatGPT desktop
// (TOML), Gemini CLI, LM Studio, LM Studio Bionic, Claude Code, Cursor; Claude desktop only when asked (--apps claude:
// it has the .mcpb). Each file: read and checked first (a file that does not parse is left alone, with the reason),
// a backup before any change, only our entry touched, written whole or not at all; running it again changes
// nothing. `uninstall` removes the entries; `status` says what is where. `--name NAME` (2026.12.04.11): an entry of
// that name instead of labt: one per instrument (dsxt, phnt, ls6t...), running the client with `--name NAME`.
let ENTRY = ENTRY_DEFAULT;
const ISSUE = 'see USER_GUIDE.md, section 1';

function isSea() { try { return require('node:sea').isSea(); } catch (e) { return false; } }

function appsFor(home, platform, appdata) {
  const P = (...a) => path.join(home, ...a);
  const claudeDir = platform === 'darwin' ? P('Library', 'Application Support', 'Claude')
    : platform === 'win32' ? path.join(appdata, 'Claude') : P('.config', 'Claude');
  return [
    { id: 'codex', name: 'ChatGPT desktop / Codex', kind: 'codex', file: P('.codex', 'config.toml'), dir: P('.codex') },
    { id: 'gemini', name: 'Gemini CLI', kind: 'mcpServers', file: P('.gemini', 'settings.json'), dir: P('.gemini') },
    { id: 'bionic', name: 'LM Studio Bionic', kind: 'bionic',
      file: P('.lmstudio', 'apps', 'bionic', '.internal', 'ng-mcp.json'), dir: P('.lmstudio', 'apps', 'bionic') },
    { id: 'lmstudio', name: 'LM Studio', kind: 'mcpServers', file: P('.lmstudio', 'mcp.json'), dir: P('.lmstudio') },
    { id: 'claude-code', name: 'Claude Code', kind: 'claude-code', file: P('.claude.json'), dir: P('.claude') },
    { id: 'cursor', name: 'Cursor', kind: 'mcpServers', file: P('.cursor', 'mcp.json'), dir: P('.cursor') },
    { id: 'claude', name: 'Claude desktop', kind: 'mcpServers', file: path.join(claudeDir, 'claude_desktop_config.json'),
      dir: claudeDir, optIn: true },
  ].map((a) => ({ ...a, present: fs.existsSync(a.dir) || fs.existsSync(a.file) }));
}

function writeWhole(file, text) {
  // the file as it was before labt first changed it kept once as <file>.labt-backup (never overwritten: later changes
  // only touch labt's own entries), then the new content written to a temporary file and renamed over it
  let backup = null;
  if (fs.existsSync(file)) {
    backup = `${file}.labt-backup`;
    if (!fs.existsSync(backup)) fs.copyFileSync(file, backup);
  } else {
    fs.mkdirSync(path.dirname(file), { recursive: true });
  }
  const tmp = `${file}.${process.pid}.labt-tmp`;
  let mode;
  try { mode = fs.statSync(file).mode & 0o777; } catch (e) { mode = 0o644; }
  fs.writeFileSync(tmp, text, { encoding: 'utf8', mode });
  fs.renameSync(tmp, file);
  return backup;
}

function readJson(file, missing) {
  if (!fs.existsSync(file)) return { data: missing === undefined ? {} : missing, text: null };
  const text = fs.readFileSync(file, 'utf8');
  if (!text.trim()) return { data: missing === undefined ? {} : missing, text };
  let data;
  try { data = JSON.parse(text); } catch (e) {
    throw new Error(`${file} is not plain JSON (${e.message}): left as it is; ${ISSUE}`);
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error(`${file}: not a JSON object: left as it is`);
  return { data, text };
}

function sameJson(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

// Codex's config.toml: our table [mcp_servers.<entry>] (and its sub-tables) replaced or removed as text; nothing else
// in the file is touched (no TOML library: the client has no packages)
function tomlOurs() {
  return new RegExp(`^\\s*\\[\\s*mcp_servers\\s*\\.\\s*(?:"${ENTRY}"|${ENTRY})(?:\\s*\\.[^\\]]*)?\\s*\\]\\s*(?:#.*)?$`);
}
const TOML_HEADER = /^\s*\[/;

function tomlWithout(text) {
  const out = [];
  let skip = false;
  for (const line of text.split(/\r?\n/)) {
    if (TOML_HEADER.test(line)) skip = tomlOurs().test(line);
    if (!skip) out.push(line);
  }
  while (out.length && out[out.length - 1].trim() === '') out.pop();
  return out.join('\n');
}

function tomlBlock(cmd) {
  const q = (s) => JSON.stringify(s);              // a TOML basic string is written as JSON writes a string
  return [`[mcp_servers.${ENTRY}]`, `command = ${q(cmd.command)}`, `args = [${cmd.args.map(q).join(', ')}]`,
    'tool_timeout_sec = 120'].join('\n');
}

function editApp(app, cmd, remove) {
  // {changed, backup, note}; throws with a sentence when the file cannot be read
  if (app.kind === 'codex') {
    const old = fs.existsSync(app.file) ? fs.readFileSync(app.file, 'utf8') : '';
    const base = tomlWithout(old);
    const next = remove ? (base ? base + '\n' : '') : (base ? `${base}\n\n` : '') + tomlBlock(cmd) + '\n';
    const ours = old.split(/\r?\n/).some((l) => tomlOurs().test(l));
    if ((remove && !ours) || next === old) return { changed: false };
    return { changed: true, backup: writeWhole(app.file, next) };
  }
  if (app.kind === 'bionic') {
    if (!fs.existsSync(app.file) && !remove) {
      throw new Error(`${app.file} is not there yet: start Bionic once, quit it, and install again`);
    }
    const { data } = readJson(app.file);
    const list = Array.isArray(data.servers) ? data.servers : [];
    const i = list.findIndex((x) => x && x.name === ENTRY);
    if (remove) {
      if (i < 0) return { changed: false };
      list.splice(i, 1);
    } else {
      const conn = { type: 'stdio', command: cmd.command, args: cmd.args };
      if (i >= 0 && sameJson(list[i].connection, conn) && list[i].enabled !== false) return { changed: false };
      if (i >= 0) list[i] = { ...list[i], enabled: true, connection: conn };
      else list.push({ id: crypto.randomUUID(), name: ENTRY, enabled: true, connection: conn });
    }
    data.servers = list;
    return { changed: true, backup: writeWhole(app.file, JSON.stringify(data, null, 2) + '\n'),
      note: 'Bionic must be closed while this changes (it may write the file again when it quits)' };
  }
  // mcpServers maps: Claude desktop, Gemini CLI, LM Studio, Cursor, Claude Code (with "type")
  const { data } = readJson(app.file);
  const servers = data.mcpServers && typeof data.mcpServers === 'object' ? data.mcpServers : {};
  if (remove) {
    if (!(ENTRY in servers)) return { changed: false };
    delete servers[ENTRY];
  } else {
    const entry = app.kind === 'claude-code' ? { type: 'stdio', command: cmd.command, args: cmd.args, env: {} }
      : { command: cmd.command, args: cmd.args };
    if (sameJson(servers[ENTRY], entry)) return { changed: false };
    servers[ENTRY] = entry;
  }
  data.mcpServers = servers;
  return { changed: true, backup: writeWhole(app.file, JSON.stringify(data, null, 2) + '\n') };
}

function entryOf(app) {
  // {command, args} of our entry, or null
  try {
    if (app.kind === 'codex') {
      const t = fs.readFileSync(app.file, 'utf8').split(/\r?\n/);
      const i = t.findIndex((l) => tomlOurs().test(l));
      if (i < 0) return null;
      const body = [];
      for (const l of t.slice(i + 1)) { if (TOML_HEADER.test(l)) break; body.push(l); }
      const get = (k) => { const m = body.find((l) => new RegExp(`^\\s*${k}\\s*=`).test(l)); return m ? JSON.parse(m.replace(/^[^=]*=\s*/, '').trim()) : null; };
      return { command: get('command') || '?', args: get('args') || [] };
    }
    const { data } = readJson(app.file);
    const e = app.kind === 'bionic' ? ((data.servers || []).find((x) => x && x.name === ENTRY) || {}).connection
      : (data.mcpServers || {})[ENTRY];
    return e ? { command: e.command || '?', args: e.args || [] } : null;
  } catch (e) { return null; }
}

function installedCommand(home, opts) {
  // {command, args, copied}: this executable (or node + this script) at its permanent place
  const sea = isSea();
  const me = sea ? process.execPath : path.resolve(__filename);
  let target = me;
  let copied = false;
  if (!opts.noCopy) {
    const dir = path.join(home, '.labt-client', 'bin');
    target = path.join(dir, sea ? (process.platform === 'win32' ? `${PROGRAM}.exe` : PROGRAM) : `${PROGRAM}.js`);
    if (path.resolve(target) !== path.resolve(me)) {
      fs.mkdirSync(dir, { recursive: true });
      try { fs.chmodSync(path.dirname(dir), 0o700); } catch (e) { /* Windows */ }
      const tmp = `${target}.${process.pid}.labt-tmp`;
      fs.copyFileSync(me, tmp);
      fs.chmodSync(tmp, 0o755);
      fs.renameSync(tmp, target);
      copied = true;
    }
  }
  const inst = ENTRY === ENTRY_DEFAULT ? [] : ['--name', ENTRY];
  return sea ? { command: target, args: inst, copied } : { command: process.execPath, args: [target, ...inst], copied };
}

// --if-mine (uninstall): only an entry that runs this program (labt's Windows setup removing the entries its older
// versions added per instrument, never an instrument's own setup's entry of the same name: labt .26)
function runsThis(entry) {
  if (!entry) return true;                                   // nothing there: nothing to remove either
  const me = realOrSame(isSea() ? process.execPath : __filename).toLowerCase();
  return [entry.command, ...(entry.args || [])].some((x) => realOrSame(String(x)).toLowerCase() === me);
}

function parseInstallArgs(argv) {
  const o = { apps: null, home: os.homedir(), noCopy: false, json: false };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    const val = () => { if (i + 1 >= argv.length) throw new Error(`${a} needs a value`); i += 1; return argv[i]; };
    if (a === '--apps') o.apps = val().split(',').map((x) => x.trim().toLowerCase()).filter(Boolean);
    else if (a.startsWith('--apps=')) o.apps = a.slice(7).split(',').map((x) => x.trim().toLowerCase()).filter(Boolean);
    else if (a === '--home') o.home = path.resolve(val());               // tests: another home folder
    else if (a === '--no-copy') o.noCopy = true;
    else if (a === '--if-mine') o.ifMine = true;
    else if (a === '--name') o.name = checkName(val());
    else if (a.startsWith('--name=')) o.name = checkName(a.slice(7));
    else if (a === '--json') o.json = true;
    else throw new Error(`unknown option ${a}`);
  }
  return o;
}

function pick(apps, wanted, forStatus) {
  if (!wanted) return apps.filter((a) => forStatus || (a.present && !a.optIn));
  if (wanted.includes('all')) return apps.filter((a) => a.present || wanted.includes(a.id));
  const ids = new Set(apps.map((a) => a.id));
  const bad = wanted.filter((w) => !ids.has(w));
  if (bad.length) throw new Error(`unknown app ${bad.join(', ')} (the apps: ${[...ids].join(', ')}, or all)`);
  return apps.filter((a) => wanted.includes(a.id));
}

function runInstall(verb, argv) {
  const o = parseInstallArgs(argv);
  ENTRY = o.name || ENTRY_DEFAULT;
  const appdata = argv.includes('--home') ? path.join(o.home, 'AppData', 'Roaming')
    : (process.env.APPDATA || path.join(o.home, 'AppData', 'Roaming'));
  const apps = appsFor(o.home, process.platform, appdata);
  const out = { ok: true, version: VERSION, verb, entry: ENTRY, apps: [] };
  if (verb === 'status') {
    for (const a of pick(apps, o.apps, true)) {
      const c = a.present ? entryOf(a) : null;
      const runs = c ? [c.command, ...c.args].filter((x) => path.isAbsolute(String(x))).every((x) => fs.existsSync(x)) : null;
      out.apps.push({ app: a.id, name: a.name, present: a.present, file: a.file, entry: c, entry_runs: runs });
    }
    return out;
  }
  const chosen = pick(apps, o.apps, false);
  const cmd = verb === 'install' ? installedCommand(o.home, o) : null;
  if (cmd) out.command = cmd;
  for (const a of chosen) {
    const r = { app: a.id, name: a.name, file: a.file };
    if (!a.present && verb === 'install') {
      r.ok = false;
      r.error = `${a.name} does not seem to be installed (no ${a.dir})`;
    } else if (verb === 'uninstall' && o.ifMine && a.present && !runsThis(entryOf(a))) {
      Object.assign(r, { ok: true, changed: false, note: 'the entry runs another program: left as it is' });
    } else {
      try {
        Object.assign(r, { ok: true }, editApp(a, cmd, verb === 'uninstall'));
      } catch (e) {
        Object.assign(r, { ok: false, error: e.message });
      }
    }
    if (!r.ok) out.ok = false;
    out.apps.push(r);
  }
  if (!chosen.length) {
    out.note = verb === 'install' ? `no chat app found to add labt-client to (looked for: ${apps.filter((a) => !a.optIn)
      .map((a) => a.name).join(', ')}); Claude desktop: install labt-client.mcpb, or --apps claude`
      : `no chat app had a ${ENTRY} entry`;
  }
  const claude = apps.find((a) => a.id === 'claude');
  const ext = path.join(path.dirname(claude.file), 'Claude Extensions');
  if (verb === 'install' && chosen.includes(claude) && fs.existsSync(ext) &&
      fs.readdirSync(ext).some((d) => d.includes('labt-client'))) {
    out.warning = 'the labt-client extension (.mcpb) is installed in Claude desktop too: switch one of them off, or the ' +
      'tools are listed twice';
  }
  return out;
}

function sayInstall(r) {
  const lines = [];
  if (r.command) {
    lines.push(`${PROGRAM} ${r.version}: ${[r.command.command, ...r.command.args].join(' ')}` +
      (r.command.copied ? ' (copied there)' : ''));
  }
  for (const a of r.apps) {
    if (r.verb === 'status') {
      lines.push(`  ${a.name}: ${!a.present ? 'not found' : !a.entry ? `no ${r.entry} entry`
        : `${r.entry} entry runs ${[a.entry.command, ...a.entry.args].join(' ')}${a.entry_runs === false ? ' (MISSING: install again)' : ''}`}`);
    } else if (!a.ok) {
      lines.push(`  ${a.name}: NOT done: ${a.error}`);
    } else {
      const what = r.verb === 'install' ? (a.changed ? 'added' : 'already there')
        : (a.changed ? 'removed' : 'no entry');
      lines.push(`  ${a.name}: ${what} (${a.file})${a.backup ? `; the file as it was before labt: ${path.basename(a.backup)}` : ''}` +
        (a.note ? `; ${a.note}` : ''));
    }
  }
  if (r.note) lines.push(r.note);
  if (r.warning) lines.push(`Note: ${r.warning}`);
  if (r.verb !== 'status' && r.apps.some((a) => a.ok && a.changed)) {
    lines.push('Quit those apps completely and open them again: they load labt-client when they start.');
  }
  return lines.join('\n');
}

function text(obj, isError) {
  return { content: [{ type: 'text', text: JSON.stringify(obj) }], isError: !!isError };
}

// -- the stdio MCP server (newline-delimited JSON-RPC), requests answered as they finish
function serve() {
  const cl = new Client();
  const send = (obj) => process.stdout.write(JSON.stringify(obj) + '\n');

  async function handle(msg) {
    const mid = msg.id; const method = msg.method; const params = msg.params || {};
    try {
      let res;
      if (method === 'initialize') {
        res = {
          protocolVersion: params.protocolVersion || PROTOCOL,
          capabilities: { tools: { listChanged: true } },
          serverInfo: { name: INSTANCE ? `labt-client-${INSTANCE}` : 'labt-client', title: INSTANCE ? `labt: ${INSTANCE}` : 'labt: a facility instrument', version: VERSION },
          instructions: INSTANCE ? `${INSTRUCTIONS}\nThis entry (${INSTANCE}) is for one instrument: pair it only with the ` +
            'PC of that instrument; pair says which instrument it reached (instrument_name). With several entries, ' +
            'say which instrument each request is for.' + (PROXY ? `\n${PROXY_INSTRUCTIONS}` : '')
            : `${INSTRUCTIONS}\n${PROXY_INSTRUCTIONS}`,
        };
      } else if (method === 'ping') {
        res = {};
      } else if (method === 'tools/list') {
        res = { tools: await cl.tools() };
      } else if (method === 'tools/call') {
        const was = cl.paired();
        res = await cl.call(params.name, params.arguments || {});
        if (cl.paired() !== was) send({ jsonrpc: '2.0', method: 'notifications/tools/list_changed' });
      } else {
        send({ jsonrpc: '2.0', id: mid, error: { code: -32601, message: `${method}: not found` } });
        return;
      }
      send({ jsonrpc: '2.0', id: mid, result: res });
    } catch (e) {
      send({ jsonrpc: '2.0', id: mid, result: text({ ok: false, error: `${e.name || 'Error'}: ${e.message}` }, true) });
    }
  }

  const rl = readline.createInterface({ input: process.stdin, terminal: false });
  rl.on('line', (line) => {
    let msg;
    try { msg = JSON.parse(line); } catch (e) { return; }
    if (!msg || typeof msg !== 'object' || !('id' in msg)) return;   // notifications (initialized, cancelled...)
    handle(msg);
  });
}

const USAGE = `labt-client ${VERSION} (the chat app runs it; no arguments: the MCP server on stdin/stdout)
  install [--apps codex,gemini,bionic,lmstudio,claude-code,cursor,claude | all] [--no-copy] [--name NAME]
                    add labt-client to your chat apps (default: every one found, except Claude desktop, which has the .mcpb)
                    --name: an entry of that name (default ${ENTRY_DEFAULT}), e.g. a second instrument of a kind (dsxt-2)
  uninstall [--apps ...] [--name NAME] [--if-mine]   remove that entry from them (--if-mine: only where it runs this program)
  status [--name NAME]   which apps have that entry, and where it runs from
  check ADDRESS     the certificate check, without a code (e.g. dsx-pc.example.edu:8873)
  --version`;

async function main(argv) {
  if (argv[0] === '--name' || argv[0] === '--instance') {
    try {
      INSTANCE = checkName(argv[1]);
    } catch (e) {
      console.log(`labt-client: ${e.message}`);
      return 2;
    }
    argv = argv.slice(2);
  }
  if (['install', 'uninstall', 'status'].includes(argv[0])) {
    let r;
    try {
      r = runInstall(argv[0], argv.slice(1));
    } catch (e) {
      console.log(argv.includes('--json') ? JSON.stringify({ ok: false, error: e.message })
        : `labt-client: ${e.message}\n\n${USAGE}`);
      return 2;
    }
    console.log(argv.includes('--json') ? JSON.stringify(r, null, 1) : sayInstall(r));
    return r.ok ? 0 : 1;
  }
  if (argv[0] === 'check') {
    if (argv.length !== 2) {
      console.log(USAGE);
      return 2;
    }
    const r = await new Client().check(argv[1]);
    console.log(JSON.stringify(r, null, 1));
    return r.ok ? 0 : 1;
  }
  if (argv[0] === '--version') {
    console.log(VERSION);
    return 0;
  }
  if (argv.length) {
    console.log(argv[0] === '--help' || argv[0] === '-h' ? USAGE : `unknown command ${argv[0]}\n\n${USAGE}`);
    return argv[0] === '--help' || argv[0] === '-h' ? 0 : 2;
  }
  serve();
  return null;
}

// Start when this file is the program: run directly (require.main), or as Claude desktop's built-in Node runs an
// extension, through a wrapper of its own (require.main is then the wrapper). With only the first test the extension
// loaded and never answered initialize: "Unable to connect to extension server" (2026-12-03, found with Nicola).
// Built into a single executable (no Node needed, 2026.12.03.16) it is always the program. Paths compared after
// resolving links (macOS: /var is /private/var), as ls6t does.
function realOrSame(p) { try { return fs.realpathSync(p); } catch (e) { return path.resolve(p); } }
const IS_PROGRAM = isSea() || require.main === module ||
  (!!process.argv[1] && realOrSame(process.argv[1]) === realOrSame(__filename));
if (IS_PROGRAM) {
  main(process.argv.slice(2)).then((rc) => { if (rc !== null) process.exitCode = rc; });
}

module.exports = { Client, split, pinKey, hex, fmtFp, refusal, knownTools, VERSION, CONNECT_S, runInstall, tomlWithout };
