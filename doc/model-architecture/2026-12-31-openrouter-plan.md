# OpenRouter: our complete plan for JARVIS

Written on 31 December 2026 from OpenRouter's live lists and our own tests. Prices and hosts change often, so check them again now and then.

**Status:** this is the plan. JARVIS hasn't been changed yet.

The comparison with Groq is in [2026-12-31-groq-vs-openrouter.md](2026-12-31-groq-vs-openrouter.md).

## In short

- **What OpenRouter is:** one key and one bill for hundreds of models. It passes each request to a company that runs the model, called a **host**.
- **Models we'd use:** GPT-OSS 20B, GPT-OSS 120B and Gemma 4 31B, with Qwen 3.8 27B as a backup.
- **Cost:** about ₹480 a month at 100 model calls a day, ₹960 at 200, and ₹1,920 at 400.
- **Extreme case:** about ₹7,100 a month. A spending limit can stop it well before that (see "Extreme cases").
- **Private data:** only hosts that promise to keep nothing. That rules out Google's own hosts.

## Which model does which job

| Job | Main model and host | Backup | Our test of the main one | First words, usual |
|---|---|---|---|---|
| Quick questions | GPT-OSS 20B on CoreWeave | GPT-OSS 20B on Groq | 16 of 16 right | 0.4 s |
| Everyday chat and actions | GPT-OSS 120B on Groq | GPT-OSS 120B on Cerebras | 77 of 80 right | 0.3 s |
| Email and calendar | GPT-OSS 120B on Groq | GPT-OSS 120B on Cerebras | 6 of 6 right | 0.3 s |
| Heavy work: documents, hard maths | GPT-OSS 120B on Crusoe | GPT-OSS 120B on Groq | 8 of 8 right (maths only) | 1.8 s |
| Reading the screen and photos | Gemma 4 31B on ModelRun | Qwen 3.8 27B on Wafer | 8 of 8 right | 0.2 s |

These stay as they are, and don't use OpenRouter:

| Job | What does it | Cost |
|---|---|---|
| Hearing you | Whisper, on your laptop | Free |
| Speaking | Ryan (English) and Manohar (Hindi), Microsoft | Free |
| 3D, pages and big builds | JARVIS, with Claude | Your Claude plan |
| Creating images | Not decided yet | – |

### Why these models

- **GPT-OSS 20B** is small, fast and very cheap. In our tests it got Hindi reminder times wrong every time, so it gets only simple questions, never Hindi or actions.
- **GPT-OSS 120B** is the strongest of the three for actions, and very fast on Groq. Its backup on Cerebras got 40 of 40 everyday actions right, at 0.6 s.
- **Gemma 4 31B** can see images, which the GPT-OSS models can't. Google made it, but it runs on other companies' servers, so Google doesn't get the pictures.
- **Not chosen:** Gemini 3.1 Flash-Lite. It did well in the tests, but it runs only on Google's hosts, which may keep some requests.

## What one request costs

A normal request for each job, with OpenRouter's fee included:

| Job | Tokens in | Tokens out | One request | 100 requests |
|---|---|---|---|---|
| Quick question | 2,500 | 200 | ₹0.01 | ₹1 |
| Everyday chat or action | 6,400 | 300 | ₹0.23 | ₹23 |
| Email or calendar | 8,000 | 400 | ₹0.29 | ₹29 |
| Heavy work | 15,000 | 3,000 | ₹0.15 | ₹15 |
| Reading the screen | 4,500 | 400 | ₹0.07 | ₹7 |

- A token is a piece of a word. You pay for what is sent (in) and what comes back (out).
- One question to JARVIS often takes two model calls when it uses a tool: one to choose the tool and one to answer.
- Heavy work costs less per request than everyday work because Crusoe is a cheaper host. On Groq it would cost ₹0.70.

## Monthly bill

| Use | Calls a day | Tokens a month | A day | A month |
|---|---|---|---|---|
| Like the test days | about 100 | about 19 million | ₹16 | **₹480** |
| Normal estimate | 200 | about 39 million | ₹32 | **₹960** |
| Heavy | 400 | about 78 million | ₹64 | **₹1,920** |

At 200 calls a day, the ₹960 is made up like this:

| Job | Calls a day | Cost a month |
|---|---|---|
| Quick questions | 60 | ₹18 |
| Everyday chat and actions | 100 | ₹690 |
| Email and calendar | 20 | ₹174 |
| Heavy work | 15 | ₹67 |
| Reading the screen | 5 | ₹10 |

JARVIS's logs show 87 and 103 calls on the two test days, with about 6,400 tokens in on average. The split between jobs and the answer lengths are guesses, so the real bill will differ. Your bank may add tax or card charges.

**How long $10 lasts:** about two months at 100 calls a day, one month at 200, or two weeks at 400.

## Extreme cases

| Case | Cost |
|---|---|
| 1,000 calls every day, normal mix | about ₹4,800 a month |
| 400 calls every day, all long (16,000 tokens in, 1,000 out) on Groq | about ₹7,100 a month |
| The biggest single request GPT-OSS 120B can take, on Groq | about ₹7 |
| The most your key allows today ($5 every day, all month) | about ₹14,800 a month |

What keeps the bill under control:

- **Prepaid credit:** you can only spend what you've bought, as long as automatic top-up is off in your account.
- **Key limit:** your key is now limited to $5 a day. That's a good stop for one day, but too high for a whole month.
- **Suggested:** a limit of **$25 a month** on the key, which is about ₹2,470. With the planned cloud server (about ₹2,250), the total stays under your ₹5,000 limit.

## Your data

**Your rule:** private data goes only to hosts that keep nothing.

- OpenRouter has a setting for this, "zero data retention". JARVIS will send it with **every** request, because your memories can be part of an ordinary question too.
- **Google's hosts are not used at all.** They're allowed under that setting, but they may keep requests flagged by safety checks for up to 90 days. JARVIS will name its hosts one by one, so a request can't go there.
- **OpenRouter itself** says it doesn't store the text of requests or answers by default. The exceptions are if you switch logging on, or if a child-safety check flags something. It does keep the time, model, token count and cost.
- **If none of our hosts is free,** JARVIS will say so, and won't send your data anywhere else.
- **The honest limits:** the text leaves your laptop for a moment, because the host must read it to answer. And "keeps nothing" is the hosts' promise, as listed by OpenRouter. We can't check it ourselves.

**Settings to check in your OpenRouter account**

1. Input and output logging: **off**.
2. Privacy: choose **"ZDR only"**, which also blocks Google's hosts.
3. Automatic top-up: **off**.
4. Key limit: **$25 a month**.

## Who made each model

| Model | Made by | Can see images | Most text at once |
|---|---|---|---|
| GPT-OSS 20B | OpenAI | No | 131,000 tokens |
| GPT-OSS 120B | OpenAI | No | 131,000 tokens |
| Gemma 4 31B | Google | Yes | 262,000 tokens |
| Qwen 3.8 27B | Alibaba | Yes | Depends on the host |

OpenAI and Alibaba made these models, but our hosts run them, so your requests don't go to the makers.

## Every host, its price, and whether it keeps your data

- Prices are in dollars per million tokens, before OpenRouter's 5.5% fee.
- "Usual wait" is OpenRouter's own figure for the last 30 minutes when this was written. From your laptop it's a little longer.
- **No** = promises to keep nothing. **No strict promise** = not on OpenRouter's "keeps nothing" list, so we don't use it.
- A host listed more than once offers different speeds, regions or versions.

### GPT-OSS 20B

| Host | In | Out | Usual wait | Keeps your data? | In our plan |
|---|---|---|---|---|---|
| Darkbloom | 0.017 | 0.085 | 0.7 s | No strict promise |  |
| DeepInfra (flex) | 0.024 | 0.112 | 0.8 s | No |  |
| CoreWeave | 0.03 | 0.13 | 0.1 s | No | **Main** |
| DeepInfra | 0.03 | 0.14 | 0.2 s | No |  |
| Parasail | 0.03 | 0.15 | 0.4 s | No |  |
| Amazon Bedrock | 0.07 | 0.3 | 0.4 s | No |  |
| Amazon Bedrock (eu-west-1) | 0.08 | 0.35 | 0.4 s | No |  |
| Groq | 0.17 | 0.36 | 0.2 s | No | Backup |
| PrimeIntellect | 0.2 | 0.3 | 0.4 s | No |  |

### GPT-OSS 120B

| Host | In | Out | Usual wait | Keeps your data? | In our plan |
|---|---|---|---|---|---|
| Near AI | 0.03 | 0.15 | 0.6 s | No |  |
| CoreWeave | 0.03 | 0.17 | 0.4 s | No |  |
| DeepInfra | 0.037 | 0.17 | 0.4 s | No |  |
| Crusoe | 0.05 | 0.25 | 0.2 s | No | **Main** for heavy work |
| DigitalOcean | 0.06 | 0.42 | 0.4 s | No |  |
| PrimeIntellect | 0.067 | 0.144 | 0.4 s | No |  |
| BaseTen (us) | 0.077 | 0.385 | 0.2 s | No |  |
| BaseTen | 0.077 | 0.385 | 0.2 s | No |  |
| Google | 0.09 | 0.36 | 0.3 s | May keep some for safety checks |  |
| Parasail | 0.1 | 0.75 | 0.3 s | No |  |
| Chutes | 0.12 | 0.5 | 2.0 s | No strict promise |  |
| SambaNova | 0.14 | 0.95 | 0.8 s | No |  |
| Amazon Bedrock | 0.15 | 0.6 | 0.5 s | No |  |
| Parasail (fast) | 0.15 | 0.75 | 0.3 s | No |  |
| Amazon Bedrock (eu-west-1) | 0.18 | 0.7 | 0.6 s | No |  |
| Groq | 0.33 | 0.71 | 0.1 s | No | **Main** for everyday, email, calendar |
| Cerebras | 0.35 | 0.75 | 0.1 s | No | Backup for everyday, email, calendar |

### Gemma 4 31B

| Host | In | Out | Usual wait | Keeps your data? | In our plan |
|---|---|---|---|---|---|
| PrimeIntellect | 0.059 | 0.098 | 0.3 s | No |  |
| Chutes | 0.095 | 0.29 | 2.3 s | No strict promise |  |
| KT | 0.1 | 0.34 | 0.6 s | No |  |
| CoreWeave | 0.1 | 0.34 | 1.0 s | No |  |
| Featherless | 0.108 | 0.324 | 1.9 s | No |  |
| Inworld (us) | 0.111 | 0.323 | 0.3 s | No |  |
| NextBit | 0.125 | 0.34 | 0.4 s | No |  |
| ModelRun | 0.125 | 0.34 | 0.3 s | No | **Main** |
| DeepInfra | 0.135 | 0.51 | 0.5 s | No |  |
| Amazon Bedrock | 0.14 | 0.4 | 0.8 s | No |  |
| Crusoe | 0.14 | 0.4 | 1.1 s | No |  |
| Friendli | 0.14 | 0.4 | 0.6 s | No |  |
| Parasail | 0.15 | 0.4 | 0.7 s | No |  |
| DeepInfra (flex) | 0.16 | 0.32 | 1.0 s | No |  |
| DeepInfra | 0.2 | 0.4 | 0.6 s | No |  |
| Inferact vLLM | 0.2 | 0.55 | 0.3 s | No |  |
| DeepInfra (priority) | 0.3 | 0.6 | 0.4 s | No |  |
| Modal | 0.34 | 0.1 | 0.5 s | No |  |
| SambaNova | 0.38 | 1.15 | 1.8 s | No |  |

### Qwen 3.8 27B

| Host | In | Out | Usual wait | Keeps your data? | In our plan |
|---|---|---|---|---|---|
| Darkbloom | 0.035 | 1.5 | 0.6 s | No strict promise |  |
| Near AI | 0.04 | 1.35 | 0.5 s | No |  |
| Modal | 0.04 | 2.3 | 0.3 s | No |  |
| PrimeIntellect (flex) | 0.06 | 1.95 | 0.4 s | No |  |
| Wafer | 0.06 | 1.96 | 0.2 s | No | Backup |
| Chutes | 0.075 | 1.56 | 1.9 s | No strict promise |  |
| River | 0.1 | 2 | 0.5 s | No |  |
| Tenstorrent | 0.13 | 1.4 | 0.4 s | No |  |
| Inferact vLLM | 0.14 | 1.6 | 0.3 s | No |  |
| DeepInfra | 0.15 | 1.88 | 0.6 s | No |  |
| Doubleword | 0.18 | 1.8 | 0.4 s | No |  |
| Inworld (us) | 0.2 | 1.1 | 0.3 s | No |  |
| CoreWeave | 0.2 | 1.25 | 0.4 s | No |  |
| ModelRun | 0.2 | 1.45 | 0.4 s | No |  |
| Reka | 0.2 | 1.5 | 0.6 s | No |  |
| PrimeIntellect | 0.24 | 2.2 | 0.3 s | No |  |
| Parasail | 0.24 | 2.2 | 0.5 s | No |  |
| Crusoe | 0.25 | 2 | 0.3 s | No |  |
| Alibaba | 0.425 | 2.55 | 0.8 s | No strict promise |  |
| PrimeIntellect (fast) | 0.45 | 3.2 | 0.2 s | No |  |
| Cloudflare | 0.45 | 3.2 | 0.3 s | No |  |
| Cerebras | 0.99 | 1.49 | 0.1 s | No |  |
## Problems found, and what JARVIS will do

| Problem | What JARVIS will do |
|---|---|
| GPT-OSS 120B on Groq sometimes sends an empty setting as "null", and Groq refuses the request (3 in 100) | Accept it, or ask again on Cerebras |
| GPT-OSS 20B is weak at Hindi and actions | Send those to the 120B model |
| A host is down or slow | Go to the backup host |
| Credit is nearly finished | Tell you early, and clearly |

## Not tested yet

- Long conversations and long documents.
- Moving to a backup in the middle of real use.
- Real voice use in JARVIS. That comes after the change, in your live test.

With so few test questions, a difference of one or two answers proves little.

## Sources

- [OpenRouter models and prices](https://openrouter.ai/api/v1/models)
- [OpenRouter's list of hosts that keep nothing](https://openrouter.ai/api/v1/endpoints/zdr)
- [Zero data retention, and what Google's hosts may keep](https://openrouter.ai/docs/guides/features/zdr) (read through search results)
- [OpenRouter fees and logging](https://openrouter.ai/docs/faq) (read through search results)
- [Dollar to rupee rate](https://open.er-api.com/v6/latest/USD): ₹93.77 to the dollar
- Our own tests on 31 December 2026, with made-up data
