# Frontier model report (2026-12-19 19:09 UTC)

## Model list changes
No changes.

## Probe results
| Provider | Model | Pass | Avg latency | Tokens in/out |
|---|---|---|---|---|
| Anthropic | claude-sonnet-5-5 | 4/4 | 0.66s | 143/26 |
| Google Gemini | gemini-3.8-flash | 1/4 | 11.19s | 15/3 |

## Regressions
- Google Gemini/gemini-3.8-flash: 4/4 -> 1/4 (failed: exact, reason, json)

## Errors
- probe Google Gemini/gemini-3.8-flash/exact: HTTP Error 503: Service Unavailable
- probe Google Gemini/gemini-3.8-flash/reason: HTTP Error 503: Service Unavailable
- probe Google Gemini/gemini-3.8-flash/json: HTTP Error 503: Service Unavailable

## Skipped (no key)
- OpenAI (set OPENAI_API_KEY)
- xAI (set XAI_API_KEY)
- Mistral (set MISTRAL_API_KEY)
- DeepSeek (set DEEPSEEK_API_KEY)
- Cohere (set COHERE_API_KEY)
- Meta Llama (set LLAMA_API_KEY)
- Alibaba Qwen (set DASHSCOPE_API_KEY)
- Moonshot Kimi (set MOONSHOT_API_KEY)

## Inventory
- **Anthropic**: 13 models
- **Google Gemini**: 75 models
