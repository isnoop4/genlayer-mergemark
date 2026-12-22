# MergeMark

Prove an open-source contribution really landed, on GenLayer
studionet. Anyone registers a repo, PR number and optional issue
number; validators fetch the public GitHub REST API themselves and the
contract stores one verdict. No bounty and no escrow — MergeMark is a
public evidence registry for maintainers, grant programs and
contributors who need a third party to verify "merged, CI green,
issue closed" without trusting a screenshot or a self-report.

Demo page: https://isnoop4.github.io/genlayer-mergemark/

## How it works

1. `register(repo, pr_number, issue_number)` — `issue_number` 0 means
   do not track an issue.
2. `check(entry_id)` — anyone triggers a check. Every validator
   fetches the PR record, the check-runs of its head commit, and the
   issue from `api.github.com`; they agree on the raw integer
   observation (merged or not, CI success / bad / pending counts,
   issue state). Deterministic contract code derives the verdict; the
   leader never chooses it:

   | Observation | Verdict |
   |---|---|
   | PR record is 404 | `NOT_FOUND` |
   | PR record unreachable | `UNVERIFIABLE` |
   | merged, CI present, no bad/pending, ≥1 success | `MERGED_CI_GREEN` |
   | merged, CI red/pending/absent/unreadable | `MERGED` |
   | still open | `OPEN` |
   | closed without merging | `CLOSED_UNMERGED` |

3. `get_entry`, `list_entries`, `get_history` — the stored record
   carries the full observation (including issue state: 1 open,
   2 closed, 3 not found), so the verdict can be re-derived from
   chain state alone.

## What this proves, and what it does not

It proves what GitHub reported at check time. A merge can be reverted
later, CI green says nothing about code quality, skipped/neutral runs
neither block nor prove green, and GitHub is trusted as the source of
record.

## Deployment

- Network: GenLayer studionet (chain 61999)
- Contract: `0xBebD5E1B6b6aFcdb70A82b193a79903179972941`
- Explorer: https://explorer-studio.genlayer.com/address/0xBebD5E1B6b6aFcdb70A82b193a79903179972941
- Deploy tx: `0xefc300825d2ebdba8430db0ee13d92e46130629cbdfba4302da7b61395919b0d` (FINALIZED / MAJORITY_AGREE)
- Deployer: `0x1246fE176184375CC93C3Dc3A13A5e69D35D5959` (throwaway account funded by the
  Studio faucet; ownership transferred in the same run)
- Owner: `0xfD7d408f5Cc0A4d507bDc41c48B4A00A8C9Fc399`
- Live check 10/10 FINALIZED / MAJORITY_AGREE: genlayer-js PR #265 (issue #241 closed) MERGED_CI_GREEN, PR #273 MERGED (CI not green), PR #271 OPEN, PR #999999 NOT_FOUND, bad repo and unknown entry refused on-chain.

## Run it yourself

```sh
python3 tests/test_logic.py          # logic tests, stdlib only
node deploy/deploy.mjs               # throwaway deployer, faucet-funded
node deploy/live-check.mjs           # seeds + verdict checks, resumable
```

No private key is needed: the deploy script creates a throwaway
account, funds it from the Studio faucet, deploys, and transfers
ownership to the long-lived studionet wallet. The live check registers
real `genlayerlabs/genlayer-js` PRs (merged with green CI, merged with
red CI, still open, and a nonexistent number) and records every
transaction in `live-check-results.json`.

MIT licence.
