# Reference sources for product context PC-001

Status: REFERENCE — original sources, kept verbatim. They are evidence of intent, not approved
requirements. The consolidated documents one level up cite them by anchor.

| File | What it is | SHA-256 |
|---|---|---|
| `CHATGPT_PRODUCT_CONTEXT_001.md` | The full shared ChatGPT conversation "Định hướng MiniRed" (2026-12-02, 14:20–17:47 UTC): 16 user + 35 assistant messages, in order, verbatim | `ca3584fe61fa1f890cd916321cfcb46e0718a3c7f1e27e524553d8db49267871` |
| `CHATGPT_PRODUCT_CONTEXT_001_R1_REVIEW_FILE.md` | The review file ChatGPT generated in A15.3 ("Independent Product & Architecture Review", 14 sections). Its text is not visible in the chat. It was recovered verbatim from the two commands that wrote it | `ff8a7d5c7082abb33011b0334666f29fe4ddca5f32c112b8634c48cdeaac779f` |

The hashes are also in `.orchestration/config.json` → `product_context_references`. The task
ledger refuses to start a product task if either file is missing or differs (`rr ready`,
`rr context`).

## Anchors
- `U<n>`: user message n. `A<n>.<k>`: k-th assistant message after U<n>. These are HTML anchors in the
  conversation file, e.g. `CHATGPT_PRODUCT_CONTEXT_001.md#A16.3`.
- `R1 §<n>`: section n of the review file.

## How the conversation was captured
- Source: `https://chatgpt.com/share/6b10d6e5-dc0c-83ec-a07d-9dd94106ef36`. Downloaded once through the
  public share backend (`/backend-api/share/<id>`, 5,250,687 bytes, SHA-256
  `34de594b8c3f62533efb5292039484b28583e86e4f6081bf0b9b6c89e58c355e`). Converted by a script that walks
  the conversation's current branch from root to leaf (222 nodes, no other branches on the path).
- Kept: every user/assistant text message. Omitted, as the file header lists: hidden reasoning,
  tool calls and outputs, system messages.
- 12 assistant messages are flagged "hidden in the ChatGPT UI": A1.2, A1.3, A1.5, A3.2, A3.4, A10.2,
  A10.4, A14.2, A14.3, A14.5, A16.2, A16.4. They are kept and labelled. A line-by-line check found
  **no line in any of them that is missing from a visible message** (they are partial or streamed
  copies of A1.4, A3.3, A10.3, A14.4 and A16.3), so they add no content.
- ChatGPT's UI-widget markup (`<card>`, `<grid>`, inline SVG, `{#each}`) is kept verbatim. The data in
  it, such as scores, checklists and figures, is part of the answer.

## What the share does NOT contain (inaccessible sources)
| Item | Where it was used | Available? |
|---|---|---|
| Attachments `ARCHITECTURE.md`, `PLAYBOOKS.md`, `PLAYBOOK_AUTHORING.md`, `SENTINEL.md` | U1 | In the repo under `docs/`. Not verified to be the same revision |
| Attachments `LATERAL.md`, `DEPLOY.md` | U1, cited throughout (P10, deployment) | **No**. Not in the share and not in this repo |
| `Pasted markdown.md` | U4 (prompt before §6 was added) | No. The final prompt with §6 is in the repo as `MiniRed_Product_Repositioning_Architecture_Refinement_v2.md` ("S1") |
| Claude artifact link | U11 | No. ChatGPT could not open it either (A11.1) |
| `MiniRed Repositioning Proposal (Copy).html` | U14 | No. The closest repo copy is `docs/strategy/REPOSITIONING_PROPOSAL.md` ("RP"); equivalence not verified |
| `MiniRed what has been built so far.md` | U16 (basis of A16.3) | **No**. Not in the share and not in the repo |
| MoMo Tech Contest rules (Điều 4, Điều 18, đề thi) | A10.3, A14.4 (web citations) | No. Only ChatGPT's paraphrase |
| `MiniRed_RedRadius_Proposal_Review_and_Required_Changes.md` | A15.3 | **Yes**. Recovered as the R1 file above |
