# Module 3: AI Decision-Support Chatbot

Answers business questions in plain language using the uploaded data.
Code: `app/services/chatbot.py` (rules engine), `app/services/llm.py` (optional LLM),
`POST /api/v1/chat` and `GET /api/v1/chat/status` (API), `frontend/src/pages/Chat.jsx` (UI, route `/chat`).

## How an answer is made

1. **Rules engine (always on).** Classifies the question, finds the campaign, metric and amount it refers to,
   and answers from the same engines as Modules 1 and 2. It is the source of truth for every number.
2. **LLM (optional).** If configured, it rewrites the rules answer more conversationally, using only
   pre-formatted facts from the analysis. Tables, evidence chips, links and suggestions stay the rules engine's.
   If the LLM fails or times out, the rules answer is returned (`llm_error` explains why).

## Questions it understands

| Intent | Example |
|---|---|
| overview | "How are we doing overall?" |
| scale | "Where should I spend more?" (Module 1) |
| worst | "Which campaign is wasting money?" (Module 2) |
| cut | "What should I cut?" (Module 2 + reallocation plan) |
| campaign | "Tell me about LinkedIn", "Should I pause Display?", "Why is Lookalike failing?" |
| compare | "Compare Brand and Generic", "Compare it with my best campaign" |
| rank | "Which campaign has the lowest CPA?", "most conversions" |
| metric | "What is my ROAS?", "What's the CTR of Display?" |
| trend | "Which campaigns are declining?", "How is it trending?" |
| scenario | "What if I spend 4 lakh?", "What if I increase budget by 20%?", "...split evenly" |
| define | "What does CTR mean?", "What is opportunity score?" |
| help | greetings and anything it can't match (`matched: false`) |

Understanding details:
- Campaigns match by full name, a distinctive word ("lookalike") or a close misspelling ("lookalke").
  Words shared by several campaigns ("search") are treated as ambiguous rather than guessed.
- Follow-ups: each answer returns `context.campaign`; send it back and "it" / "that campaign" resolve to it.
- Amounts: "3 lakh", "₹2.5L", "50k", "1.2 crore", "20%", "double", "halve".
- Efficiency rankings skip campaigns with fewer than 3 conversions and say so.
- "Should I pause/increase X?" gives a yes/no that always agrees with Modules 1 and 2.

## API

`POST /api/v1/chat`
```json
{ "question": "should I pause it?", "records": [...], "context": {"campaign": "Display - Awareness"},
  "history": [{"role": "user", "content": "..."}], "currency_symbol": "₹" }
```
Response: `answer` (text with "- " bullets and **bold**), `intent`, `matched`, `evidence` [{label, value}],
`table` {columns, rows} or null, `suggestions`, `links` [{to, label}], `context`, `engine` ("rules" or "llm"),
`model`/`usage` when an LLM wrote it, `rules_answer` (always the grounded text), `llm_error` on fallback.

## Configuring an LLM (optional)

| Setting | Anthropic | OpenAI-compatible | Local (Ollama) |
|---|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `openai` | `openai` |
| `LLM_API_KEY` | required | required | not needed |
| `LLM_MODEL` | optional (default `claude-haiku-5-5`) | required | e.g. `llama3.1` |
| `LLM_BASE_URL` | optional | optional | `http://localhost:11434/v1` |

`LLM_TIMEOUT_SECONDS` defaults to 20. Uses only the Python standard library (no new dependency).

## Not in scope

Conversations are kept in the browser (sessionStorage, per dataset) because there is no login yet.
The `chat_sessions` / `chat_messages` tables are ready for saving them once authentication (supporting service 5) exists.
