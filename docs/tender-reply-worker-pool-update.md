# Replacement text for the Worker Pool section of `reply-to-tender-llm-generation-and-retrieval.md`

For the sibling to add in its PR #29 (one editor of the file, so nothing is edited in two places). Each block replaces the line named, in the section `## Reply: Worker Pool (llm-retrieval-generation-workers)` as merged in `main` (877f33c). Written 2 December 2026, after the Worker Pool re-pinned to `engine-v1.3.2` (PR #5 in `llm-retrieval-generation-workers`, CI green, not yet merged).

**Line 102, the status labels.** Replace with:

> Status labels: **Built** (in the Worker Pool's tree and tested; the Worker Pool is pinned to the engine tag `engine-v1.3.2`), **Position** (our view), **Not ours** (owner named), **Open**.

**Line 107, the LLM-2 row of the summary table.** Replace the status cell `Built, the IAM headers Staged` with `Built`.

**Line 119, "How IAM is called".** Replace the sentences from "The pinned engine (`engine-v1.1.0`) does not set these headers yet." to the end of the line with:

> The pinned engine, the tag `engine-v1.3.2` (on `7d72479`), makes the IAM calls with these headers and maps IAM's answers into typed errors; the Worker Pool maps them to run outcomes as the next bullet says. Tested on the real engine against an IAM stub, not against IAM itself.

**Line 120, "What the Worker Pool does with the answer".** Replace "(staged with that engine)" with "(built)", and delete the last sentence ("With the pinned engine today an empty scope ends the run `scope_revoked` and an IAM failure is an untyped retry.").

**Not changed, still true:**
- LLM-7: the refiner is given no facts today. After the engine tag that carries `load_facts` (1.5.0), stage 2 can receive the established facts; until the Worker Pool re-pins to it, the statement stands.
- LLM-8: `CONTENT_CHECK_FAILED` is not told apart from an internal failure mid-run until the engine types it.
- LLM-9: unchanged.

**One test note for the sibling.** After engine 1.5.0 deletes checkpoint rows at section completion, the Worker Pool's real-engine test `test_writes_on_the_real_engine.py` (checkpoint appends, by design) must assert on the checkpoint rows before `save_section`, not after. The Worker Pool will change it at the re-pin.
