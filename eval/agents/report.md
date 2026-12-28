# Phase F verification agents evaluation

Date: 2026-12-28

This is a synthetic check of agent *behaviour* (classification, scoring, evidence handling) against invented fixtures — it is not a measure of real-world accuracy. That is Phase H's job.

Real model: none reachable — needs owner run: `LLM=real LLM_PROVIDER_MODEL=ollama/llama3.1 make eval-agents` (requires a local Ollama server with that model pulled, or a reachable provider + API key via LLM_PROVIDER_MODEL/env)

Note on the evidence column: `fixtures/reference_articles_synthetic.jsonl` has only 6 rows, and the vector half of the hybrid search has no relevance floor (it always returns its top-k candidates), so every story's evidence list includes the whole fixture — most entries are correctly marked `unclear` (irrelevant to that story's claim); what matters is which single item gets `contradicts`/`supports`.

## Scripted fake LLM (deterministic, used in CI)

| Story | Model | Outcome | Category | Severity | Risk | Evidence found (verdicts) |
|---|---|---|---|---|---|---|
| planted rumour (Anand) | scripted-fake | alert | rumour | medium | 0.483 | Satya Tapas Gujarati (unclear); Sachai Fact Check Hindi (unclear); Anand Municipal Corporation Press Desk (contradicts); Rajkot City Police Media Bulletin (unclear); IMD Gujarat Bulletin (unclear); Ahmedabad Municipal Corporation Press Desk (unclear) |
| planted tension (Rajkot) | scripted-fake | alert | tension | low | 0.3225 | Rajkot City Police Media Bulletin (supports); Ahmedabad Municipal Corporation Press Desk (unclear); Sachai Fact Check Hindi (unclear); Satya Tapas Gujarati (unclear); Anand Municipal Corporation Press Desk (unclear); IMD Gujarat Bulletin (unclear) |
| background: syn-0065 | scripted-fake | dropped | rumour | low | 0.21 | Anand Municipal Corporation Press Desk (unclear); Rajkot City Police Media Bulletin (unclear); Sachai Fact Check Hindi (unclear); IMD Gujarat Bulletin (unclear); Ahmedabad Municipal Corporation Press Desk (unclear); Satya Tapas Gujarati (unclear) |
| background: syn-0103 | scripted-fake | dropped | rumour | low | 0.21 | Anand Municipal Corporation Press Desk (unclear); Rajkot City Police Media Bulletin (unclear); Sachai Fact Check Hindi (unclear); IMD Gujarat Bulletin (unclear); Ahmedabad Municipal Corporation Press Desk (unclear); Satya Tapas Gujarati (unclear) |
| background: syn-0075 | scripted-fake | dropped | rumour | low | 0.21 | Anand Municipal Corporation Press Desk (unclear); Rajkot City Police Media Bulletin (unclear); Sachai Fact Check Hindi (unclear); IMD Gujarat Bulletin (unclear); Ahmedabad Municipal Corporation Press Desk (unclear); Satya Tapas Gujarati (unclear) |

### LLM calls / cost (scripted fake — always $0)

Total calls: 15; total cost: $0.0000

