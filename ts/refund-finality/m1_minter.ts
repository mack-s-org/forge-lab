// Link X16: M1-Gated Refund Signer (consumes the CakeML M1 binary via scripts/m1_fail_closed.py,
// NOT the compiled Dafny JS checker!).
//
// Enforces:
//   - D0..D12 fail-closed M1 decision via scripts/m1_fail_closed.py (pinned SHA-256, strict parse,
//     exact canonical frame, exit 0, empty stderr, bounded output).
//   - D13 transition conservation & binding: post.chargeId == pre.chargeId, post.original == pre.original,
//     post.refundEnabled == pre.refundEnabled, post.remaining == pre.remaining - amount,
//     intent == (pre.chargeId, req.requestId, req.amount, req.reason), non-negative money bounds.
//   - Single-use per (chargeId, requestId) via durable MintMemory (and optional authoritative SQLite store).
//   - Canonical Ed25519 signing compatible with sink.ts (KEYID_DOMAIN, signedBytes, canon).
//
// Usage:
//   node --import tsx ts/refund-finality/m1_minter.ts <m1-exe> <m1-sha256> <spec-lock> <key-file> [<sink-store> <mint-memory>]
import { spawnSync } from "node:child_process";
import { sign } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  ChargeState, DOMAIN, KEYID_DOMAIN, Transition, canon, isState, isTokenBody, isTransition, sha256hex, signedBytes, stateSha256,
} from "./encoding";
import { SigningKey, loadSigningKey } from "./keyfile";
import { MintMemory } from "./mintmemory";

const MAX_MONEY = 9223372036854775807n;
const [m1ExePath, m1ExpectedSha, specLockPath, keyPath, storePath, memoryPath] = process.argv.slice(2);
if (!m1ExePath || !m1ExpectedSha || !specLockPath || !keyPath || process.argv.length > 8) {
  process.stderr.write(
    "usage: m1_minter.ts <m1-exe> <m1-sha256> <spec-lock> <key-file> [<sink-store> <mint-memory>]\n",
  );
  process.exit(2);
}
if ((storePath !== undefined) !== (memoryPath !== undefined)) {
  process.stderr.write("m1_minter.ts: store and mint-memory must be supplied together\n");
  process.exit(2);
}
if (process.env.NODE_OPTIONS !== undefined && process.env.NODE_OPTIONS !== "") {
  process.stderr.write("m1_minter.ts: refused to start: NODE_OPTIONS is set\n");
  process.exit(2);
}

const m1CallerScript = resolve(__dirname, "../../scripts/m1_fail_closed.py");
const m1ExeResolved = resolve(m1ExePath);
const specLockSha256 = sha256hex(readFileSync(resolve(specLockPath)));
const checkerSha256 = sha256hex(Buffer.concat([
  Buffer.from("m1-cakeml-signer-v1\n", "utf8"),
  Buffer.from(m1ExpectedSha + "\n", "utf8"),
  readFileSync(m1CallerScript),
  readFileSync(resolve(__dirname, "m1_minter.ts")),
  readFileSync(resolve(__dirname, "encoding.ts")),
]));

let signingKey: SigningKey;
try { signingKey = loadSigningKey(keyPath); } catch (error) {
  process.stderr.write("m1_minter.ts: refused to start: " + String((error as Error).message) + "\n");
  process.exit(2);
}
const { privateKey, keyId } = signingKey;

const memMap = new Map<string, { bodyBytes: Buffer; preStateSha256: string }>();
let durable: MintMemory | null = null;
if (memoryPath !== undefined) {
  try { durable = MintMemory.open(memoryPath); } catch (error) {
    process.stderr.write("m1_minter.ts: refused to start: " + String((error as Error).message) + "\n");
    process.exit(2);
  }
  for (const r of durable.records) {
    const parsed = JSON.parse(r.body.toString("utf8"));
    memMap.set(r.chargeId + "\0" + r.requestId, { bodyBytes: r.body, preStateSha256: parsed.preStateSha256 });
  }
}

function checkStore(pre: ChargeState, requestId: string): { ok: true } | { ok: false; reason: string } {
  if (storePath === undefined) return { ok: true };
  const p = resolve(storePath);
  if (!existsSync(p)) return { ok: false, reason: "store: the store path is gone" };
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const db = new (require("node:sqlite").DatabaseSync)(p, { readOnly: true });
  try {
    db.exec("PRAGMA busy_timeout = 5000");
    db.exec("BEGIN");
    const row = db.prepare("SELECT blob FROM state WHERE id = 1").get() as { blob: unknown } | undefined;
    if (!row || typeof row.blob !== "string") return { ok: false, reason: "store: no authoritative state" };
    if (row.blob !== canon(pre)) return { ok: false, reason: "core: Refuse" };
    const srow = db.prepare("SELECT token FROM settled WHERE request_id = ?").get(requestId) as { token: unknown } | undefined;
    if (srow !== undefined) return { ok: false, reason: "attempt completed: use a new request id" };
    return { ok: true };
  } catch (e) {
    return { ok: false, reason: "store: " + String((e as Error).message) };
  } finally {
    try { db.exec("COMMIT"); } finally { db.close(); }
  }
}

function callM1FailClosed(pre: ChargeState, t: Transition): { ok: true; amount: string; reason: string } | { ok: false; reason: string } {
  const payload = JSON.stringify({
    charge: pre.chargeId,
    request: t.request.requestId,
    original: pre.original,
    remaining: pre.remaining,
    enabled: pre.refundEnabled,
    opened: true,
    candidate: true,
    amount: t.request.amount,
    reason: t.request.reason,
  });
  const res = spawnSync("python3", [m1CallerScript, "--decide-json", "--exe", m1ExeResolved, "--sha256", m1ExpectedSha], {
    input: payload,
    encoding: "utf8",
    timeout: 65000,
    maxBuffer: 1024 * 1024,
  });
  if (res.error || res.status !== 0 || (res.stderr && res.stderr.length > 0)) {
    return { ok: false, reason: "m1_caller: fail-closed refusal" };
  }
  let parsed: any;
  try { parsed = JSON.parse(res.stdout.trim()); } catch {
    return { ok: false, reason: "m1_caller: invalid json" };
  }
  if (parsed.verdict !== "AUTHORIZED") {
    return { ok: false, reason: "m1: " + String(parsed.verdict) + ": " + String(parsed.reason ?? "") };
  }
  if (parsed.amount !== t.request.amount || parsed.reason !== t.request.reason) {
    return { ok: false, reason: "m1: echoed amount or reason mismatch" };
  }
  return { ok: true, amount: parsed.amount, reason: parsed.reason };
}

function checkTransitionConservation(pre: ChargeState, t: Transition): string | null {
  const orig = BigInt(pre.original);
  const rem = BigInt(pre.remaining);
  const amt = BigInt(t.request.amount);
  const postOrig = BigInt(t.post.original);
  const postRem = BigInt(t.post.remaining);
  if (orig < 0n || orig > MAX_MONEY || rem < 0n || rem > orig || amt < 0n || amt > rem) {
    return "conservation: amount/balance bounds";
  }
  if (t.post.chargeId !== pre.chargeId || postOrig !== orig || t.post.refundEnabled !== pre.refundEnabled) {
    return "conservation: immutable charge fields changed";
  }
  if (postRem !== rem - amt) {
    return "conservation: post.remaining != pre.remaining - amount";
  }
  if (t.intent.chargeId !== pre.chargeId || t.intent.requestId !== t.request.requestId ||
      t.intent.amount !== t.request.amount || t.intent.reason !== t.request.reason) {
    return "conservation: intent fields do not match request/charge";
  }
  return null;
}

function issue(pre: ChargeState, t: Transition): { bytes: Buffer; bodyText: string; body: any } | string {
  const preText = canon(pre);
  const preStateSha256 = stateSha256(pre);
  if (preStateSha256 !== sha256hex(preText)) return "conversion: pre hash";

  // 1. Check durable single-use memory BEFORE state or M1 decision (same order as IssueAuth)
  const memKey = pre.chargeId + "\0" + t.request.requestId;
  const candidateBody = {
    checkerSha256,
    domain: DOMAIN,
    intent: t.intent,
    post: t.post,
    preStateSha256,
    requestId: t.request.requestId,
    specLockSha256,
  };
  if (!isTokenBody(candidateBody)) return "conversion: invalid token body";
  const bodyText = canon(candidateBody);
  const bodyBytes = Buffer.from(bodyText, "utf8");

  const existing = memMap.get(memKey);
  if (existing !== undefined) {
    if (existing.bodyBytes.equals(bodyBytes)) {
      return { bytes: bodyBytes, bodyText, body: candidateBody };
    }
    return existing.preStateSha256 !== preStateSha256
      ? "stale candidate: use a new request id"
      : "other candidate: use a new request id";
  }

  // 2. Check authoritative store if configured
  const stCheck = checkStore(pre, t.request.requestId);
  if (!stCheck.ok) return stCheck.reason;

  // 3. Check transition conservation & intent binding (D13)
  const consErr = checkTransitionConservation(pre, t);
  if (consErr !== null) return consErr;

  // 4. Ask the pinned CakeML M1 binary via the fail-closed caller (X15/X16) — NO compiled Dafny checker!
  const m1 = callM1FailClosed(pre, t);
  if (!m1.ok) return m1.reason;

  // 5. Durable append BEFORE in-memory update or signing
  if (durable !== null) {
    try { durable.append({ chargeId: pre.chargeId, requestId: t.request.requestId, body: bodyBytes }); }
    catch (error) { return "mint memory: " + String((error as Error).message); }
  }
  memMap.set(memKey, { bodyBytes, preStateSha256 });
  return { bytes: bodyBytes, bodyText, body: candidateBody };
}

process.stdout.write(JSON.stringify({
  ready: true,
  mode: "m1-cakeml-gated",
  m1Sha256: m1ExpectedSha,
  publicKeyPem: signingKey.publicKeyPem,
  keyId,
  specLockSha256,
  checkerSha256,
}) + "\n");

const utf8 = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
function handle(line: string): void {
  let id: number | null = null;
  try {
    const msg = JSON.parse(line);
    if (msg === null || typeof msg !== "object" || Array.isArray(msg)) throw new Error("message shape");
    if (typeof msg.id !== "number" || !Number.isSafeInteger(msg.id) || msg.id < 0) throw new Error("message id");
    id = msg.id;
    if (Object.keys(msg).sort().join(",") !== "id,pre,transition") throw new Error("message shape");
    const pre: unknown = msg.pre, transitionMsg: unknown = msg.transition;
    if (!isState(pre) || !isTransition(transitionMsg)) throw new Error("shape");
    const issued = issue(pre, transitionMsg);
    if (typeof issued === "string") throw new Error(issued);
    const envelope = signedBytes(issued.body, keyId);
    const signature = sign(null, envelope, privateKey).toString("base64");
    const tokenText = canon({ body: issued.body, keyId, signature });
    process.stdout.write("{\"id\":" + String(id) + ",\"ok\":true,\"token\":" + tokenText + "}\n");
  } catch (error) {
    process.stdout.write(JSON.stringify({ id, ok: false, reason: String((error as Error).message) }) + "\n");
  }
}

let held: Buffer[] = [], heldBytes = 0;
process.stdin.on("data", (chunk: Buffer) => {
  let start = 0;
  while (start < chunk.length) {
    const nl = chunk.indexOf(0x0a, start), end = nl === -1 ? chunk.length : nl;
    if (end > start) { held.push(Buffer.from(chunk.subarray(start, end))); heldBytes += end - start; }
    if (nl === -1) break;
    const raw = Buffer.concat(held, heldBytes); held = []; heldBytes = 0;
    let line: string | null = null;
    try { line = utf8.decode(raw); } catch { line = null; }
    if (line === null) process.stdout.write(JSON.stringify({ id: null, ok: false, reason: "message is not UTF-8" }) + "\n");
    else handle(line);
    start = nl + 1;
  }
});
