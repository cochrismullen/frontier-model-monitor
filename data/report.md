# Frontier model report (2026-12-21 21:58 UTC)

## Model list changes
### Anthropic
- NEW: `claude-opus-5-6`
- NEW: `claude-sonnet-5-6`

## Probe results
| Provider | Model | Pass | Avg latency | Tokens in/out |
|---|---|---|---|---|
| Anthropic | claude-sonnet-5-5 | 4/4 | 0.68s | 143/26 |
| Google Gemini | gemini-3.8-flash | 3/3 | 45.56s | 65/6 |

## Errors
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
- **Anthropic**: 15 models
- **Google Gemini**: 75 models
