// Live check on the deployed studionet instance, driven by data/plan.json:
// each check sends one write (fee-aware, one at a time, resumable via
// live-check.state.local.json) and then verifies stored state by reading
// the contract back. A throwaway faucet-funded account sends everything;
// no private key is needed. Expected verdicts were verified against the
// real public sources when the plan was written; a mismatch is recorded
// as a failed check with the actual value, never silently re-expected.
// Exit: 0 all pass · 1 a check failed · 3 rate-limited · 4 pending.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { fileStore, openJournal, refusedOnChain, sendOnce, succeeded } from "./v2-helpers.mjs";
import { createStudioChain } from "./studio-chain.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const plan = JSON.parse(readFileSync(path.join(ROOT, "data", "plan.json"), "utf8"));
const deployment = JSON.parse(readFileSync(path.join(ROOT, "deployment.json"), "utf8"));
const contract = deployment.contractAddress;
const journal = openJournal(fileStore(path.join(ROOT, "live-check.state.local.json")), { contract: contract.toLowerCase() });
if (journal.data.finishedAt) {
  console.log(`Live check already finished at ${journal.data.finishedAt}. Move live-check.state.local.json away for a new run (ids in plan.json assume a fresh contract).`);
  process.exit(0);
}
const chain = createStudioChain({ contract });
const results = {
  network: "studionet", chainId: 61999, project: plan.name, contract,
  explorer: deployment.explorer, startedAt: journal.data.startedAt,
  resumed: journal.resumed, checks: [],
};
const writeResults = () => writeFileSync(path.join(ROOT, "live-check-results.json"),
  JSON.stringify(results, (_k, v) => (typeof v === "bigint" ? v.toString() : v), 2) + "\n");
const account = await journal.memo("account", async () => chain.newAccount());
results.checker = account.address;
await journal.memo("funded", async () => { await chain.fund(account.address, 5); return 5; });

function fieldOf(obj, field) {
  return field.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
}

for (const check of plan.checks) {
  const entry = { name: check.label, fn: check.fn, args: check.args, expectRefusal: Boolean(check.expectRefusal) };
  try {
    const info = await sendOnce(journal, chain, check.label,
      { key: account.key, from: account.address, fn: check.fn, args: check.args, value: 0n, expectRefusal: Boolean(check.expectRefusal) }, console.log);
    entry.tx = info.tx; entry.status = info.status; entry.consensus = info.consensus; entry.execution = info.execution;
    if (check.expectRefusal) {
      entry.pass = refusedOnChain(info);
    } else if (!succeeded(info) || info.consensus !== "MAJORITY_AGREE") {
      entry.pass = false;
      entry.error = `ended ${info.status} / ${info.consensus} / ${info.execution}`;
    } else if (check.verify) {
      const raw = await journal.memo(`verify:${check.label}`, async () => {
        const v = await chain.read(check.verify.fn, check.verify.args);
        return typeof v === "string" ? v : String(v);
      });
      let parsed = raw;
      try { parsed = JSON.parse(raw); } catch { /* plain value */ }
      entry.verify = { fn: check.verify.fn, args: check.verify.args, field: check.verify.field || null, record: parsed };
      const actual = check.verify.field ? fieldOf(parsed, check.verify.field) : parsed;
      entry.actual = actual;
      const expected = check.verify.equalsAny || [check.verify.equals];
      entry.expected = expected;
      entry.pass = expected.some((e) => JSON.stringify(e) === JSON.stringify(actual));
    } else {
      entry.pass = true;
    }
  } catch (e) {
    if (e && ["RateLimitError", "PendingError", "UnknownOutcomeError", "ConfigError"].includes(e.name)) {
      results.stopped = { reason: e.name, message: e.message, at: new Date().toISOString() };
      results.checks.push(entry); writeResults();
      console.error(`STOPPED ${e.name}: ${e.message}`);
      process.exit(e.exitCode || 1);
    }
    entry.pass = false;
    entry.error = String(e && e.message ? e.message : e).slice(0, 400);
  }
  results.checks.push(entry);
  console.log(`${entry.pass ? "PASS" : "FAIL"}  ${entry.name}${entry.actual !== undefined ? `  actual=${JSON.stringify(entry.actual)}` : ""}${entry.error ? " — " + entry.error : ""}`);
  writeResults();
}
results.passed = results.checks.filter((c) => c.pass).length;
results.failed = results.checks.length - results.passed;
results.finishedAt = new Date().toISOString();
results.rpcRequests = chain.guard.total;
writeResults();
if (results.failed === 0) {
  if (journal.data.memo.account) delete journal.data.memo.account.key;
  journal.data.finishedAt = results.finishedAt;
  journal.save();
}
console.log(`\n${results.passed} of ${results.checks.length} checks pass · ${chain.guard.total} RPC requests`);
process.exit(results.failed === 0 ? 0 : 1);
