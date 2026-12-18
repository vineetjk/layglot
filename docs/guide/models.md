# Choosing a model

Layglot works with any server that speaks the OpenAI chat API: [Ollama](https://ollama.com), [vLLM](https://docs.vllm.ai), [llama.cpp](https://github.com/ggml-org/llama.cpp) server, LM Studio, LiteLLM, or a hosted API.

```bash
export LAYGLOT_API_BASE=http://localhost:11434/v1   # the server's /v1 address
export LAYGLOT_MODEL=qwen2.5:7b-instruct
export LAYGLOT_API_KEY=                              # if the server needs one
```

## Which model

- **Start with Qwen.** Qwen models are trained on a lot of Chinese and English technical text. `qwen2.5:7b-instruct` runs on an 8 GB GPU and is a good first test; larger Qwen models handle unusual wording and long notes better.
- **Try a few on your own drawings.** Run the same sheets through two models and compare; [Results](/results) shows how to make side-by-side pictures with your own model.
- **The glossary does a lot of the work.** On drawings most labels are standard terms. Those come from the [glossary](./glossary) and never reach the model, so even a small model gives consistent results on them.

## Thinking models

Models that "think" before answering (Qwen3 and similar) are much slower for this kind of work, and gain little. Turn thinking off with:

```bash
export LAYGLOT_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
```

The JSON is added to every request, so it can carry any other option your server accepts.

## How the model is called

Labels are sent in batches as a JSON list, so a page costs a few requests, and `LAYGLOT_CONCURRENCY` (default 4) requests run at the same time. Part numbers and codes inside a label are replaced by placeholders before the text is sent and put back afterwards, so the model cannot change them. Every translation is cached (`cache.sqlite` in the data folder), so a label seen before costs nothing the next time.

## Without a model

`--backend echo` keeps the text as it is. It is useful for checking OCR, layout and speed without a GPU; the tests use a small stand-in server instead.
