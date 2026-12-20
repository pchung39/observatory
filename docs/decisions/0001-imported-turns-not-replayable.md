# 0001: Imported turns are not replayable (yet); the proxy stays the path to exact turns

Date: 2026-12-19 · Status: accepted · Spike: plan step 1.2b

## Question

Newer Claude Code transcripts contain `api-request`, `api-request-shape` and `api-request-blob`
records. Can the exact request body of each turn be rebuilt from them? If so, imported
sessions could be replayed without the recording proxy.

## What the records are

The spike looked at structure, hashes and counts only, never content.

- **Content-addressed.** Each hash is the SHA-256 of the canonical JSON: compact, key-sorted,
  with non-ASCII characters left as-is.
  - `api-request-shape` holds the `system` and `tools` of a request.
  - `api-request-blob` holds one message.
- **Delta-encoded.** Each `api-request` points at the previous assistant message
  (`thread.previous_message_id`). Its `messages` are the previous request's first `keep`
  messages, followed by the `tail` hashes.
- **The other request fields:**
  - `params` holds model, betas, `max_tokens`, thinking, context management and effort.
  - `cacheControl` lists where the `cache_control` markers go.
- **A digest of the whole request.** `requestDigest` is the SHA-256 of the canonical JSON of
  `params` + `system` + `tools` + `messages`, with the cache markers applied. This was verified
  on the first request of a chain.

## What can be rebuilt

- **Shape, params, betas, cache markers:** verified.
- **User messages and tool results (blobs):** present and verified.
- **The previous assistant reply** is not stored as a blob, so it has to be rebuilt from the
  transcript's assistant entries. Results from one 157-turn session:
  - text-only replies: 10 of 10 matched
  - replies with tool calls: 25 of 130 matched

  Mismatches have the same tool input keys but different values. The values in `call-started`
  didn't fix it either.
- **Because requests chain,** one unverifiable reply breaks every later turn in the session.

## Decision

- An imported turn is marked `replayable` **only if its rebuilt body matches `requestDigest`.**
  Never "close enough": the screen compares candidates against the exact request the baseline
  saw, and a silently altered request would make that comparison meaningless.
- With today's format, few turns verify. **`observatory record` remains the main path to
  replayable turns.**
- The importer recognises the new record types (so it doesn't warn about a format change), but
  doesn't rebuild requests yet.

## Revisit when

- Claude Code starts storing assistant replies as blobs, or its tool inputs as sent. Then
  digest-verified rebuilding would cover whole sessions.
- Worth re-running the spike on a newer Claude Code version before phase 3.
