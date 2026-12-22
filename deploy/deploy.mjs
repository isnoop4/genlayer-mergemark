// Deploy to GenLayer studionet (chain 61999), fee-aware, one tx at a time.
// No private key is needed or accepted: a throwaway account is created,
// funded by the Studio faucet (sim_fundAccount), deploys the contract, and
// transfers ownership to OWNER (the long-lived studionet wallet). The
// throwaway key lives only in deploy.state.local.json (mode 600,
// git-ignored) and is scrubbed when the run finishes.
// Resumable: rerunning confirms sent transactions instead of re-sending.
// The deployed address is the deploy tx's to_address (on fee-charging
// studionet the raw receipt's `to` is the consensus contract).
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ConfigError, fileStore, openJournal, sendOnce, succeeded, A } from "./v2-helpers.mjs";
import { createStudioChain } from "./studio-chain.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const plan = JSON.parse(readFileSync(path.join(ROOT, "data", "plan.json"), "utf8"));
const OWNER = plan.owner;
const stateFile = path.join(ROOT, "deploy.state.local.json");
const journal = openJournal(fileStore(stateFile), { project: plan.name });
if (journal.data.finishedAt) {
  console.log(`Deploy already finished at ${journal.data.finishedAt}. Move deploy.state.local.json away for a new deploy.`);
  process.exit(0);
}
const chain = createStudioChain({});
const account = await journal.memo("account", async () => chain.newAccount());
console.log(`${plan.name} deploy · throwaway deployer ${account.address}`);
await journal.memo("funded", async () => { await chain.fund(account.address, 5); return 5; });

// Deploy step with the same send-at-most-once discipline as sendOnce.
let contract = journal.get("contract");
if (!contract) {
  let record = journal.step("deploy");
  if (record && record.state === "sending") {
    const nonce = await chain.nonce(account.address);
    if (nonce !== record.nonce) throw new Error("Deploy may have been sent but its hash was not saved; nothing re-sent. Check the deployer on the explorer.");
    record = null;
  }
  if (!record) {
    const nonce = await chain.nonce(account.address);
    journal.setStep("deploy", { state: "sending", nonce, at: new Date().toISOString() });
    const code = readFileSync(path.join(ROOT, "contracts", plan.contractFile), "utf8");
    const sent = await chain.deploy({ key: account.key, code, args: [] });
    record = journal.setStep("deploy", { state: "sent", nonce, hash: sent.hash, at: new Date().toISOString() });
    console.log(`  > deploy: sent ${sent.hash}`);
  }
  const final = await chain.wait(record.hash);
  console.log(`  deploy: ${final.status} / ${final.consensus} / ${final.execution}`);
  if (final.status !== "FINALIZED" || final.execution !== "FINISHED_WITH_RETURN") throw new Error("Deploy did not finalize with a return");
  contract = final.to_address;
  if (!/^0x[0-9a-fA-F]{40}$/.test(contract || "")) throw new Error("Could not resolve contract address from deploy tx to_address");
  journal.setStep("deploy", { ...record, state: "done", info: final });
  journal.set("contract", contract);
  journal.set("deployTx", record.hash);
}
console.log("Contract:", contract);

const at = chain.at(contract);
const ownerNow = await at.read("get_owner", []);
if (String(ownerNow).toLowerCase() !== OWNER.toLowerCase()) {
  const info = await sendOnce(journal, at, "transfer_ownership",
    { key: account.key, from: account.address, fn: "transfer_ownership", args: [A(OWNER)], value: 0n }, console.log);
  if (!succeeded(info)) throw new Error(`transfer_ownership ended ${info.status} / ${info.execution}`);
}
const ownerAfter = await at.read("get_owner", []);
if (String(ownerAfter).toLowerCase() !== OWNER.toLowerCase()) throw new Error(`owner read-back ${ownerAfter} != ${OWNER}`);

const out = {
  network: "studionet", chainId: 61999, rpc: chain.rpcUrl,
  deployer: account.address, deployerNote: "throwaway account funded by the Studio faucet; ownership transferred to owner in the same run",
  owner: OWNER,
  deployTx: journal.get("deployTx"),
  deployStatus: "FINALIZED / MAJORITY_AGREE / FINISHED_WITH_RETURN",
  contractAddress: contract,
  explorer: `https://explorer-studio.genlayer.com/address/${contract}`,
};
const text = JSON.stringify(out, null, 2) + "\n";
writeFileSync(path.join(ROOT, "deployment.json"), text);
if (existsSync(path.join(ROOT, "docs"))) writeFileSync(path.join(ROOT, "docs", "deployment.json"), text);
if (journal.data.memo.account) delete journal.data.memo.account.key;
journal.data.finishedAt = new Date().toISOString();
journal.save();
console.log(JSON.stringify(out, null, 2));
