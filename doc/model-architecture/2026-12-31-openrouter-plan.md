# OpenRouter: our complete plan for JARVIS

Written on 31 December 2026 from OpenRouter's live lists and our own tests. Prices and hosts change often, so check them again now and then.

**Status:** built into JARVIS on 31 December 2026 and tested with made-up data. Your live voice test comes next. Two things changed while building; see "What changed when we built it".

The comparison with Groq is in [2026-12-31-groq-vs-openrouter.md](2026-12-31-groq-vs-openrouter.md).

## In short

- **What OpenRouter is:** one key and one bill for hundreds of models. It passes each request to a company that runs the model, called a **host**.
- **Models we use:** GPT-OSS 20B, GPT-OSS 120B and Gemma 4 31B, with Qwen 3.8 27B as a backup. Kimi K3.2 Flash writes documents and pages, with DeepSeek V4.1 Flash as its backup.
- **Cost:** about ₹480 a month at 100 model calls a day, ₹960 at 200, and ₹1,920 at 400.
- **Extreme case:** about ₹7,100 a month, but your $20 limit stops it at about ₹1,980 (see "Extreme cases").
- **Private data:** only hosts that promise to keep nothing. That rules out Google's own hosts.

## Which model does which job

| Job | Main model and host | Backup | Our test of the main one | First words, usual |
|---|---|---|---|---|
| Quick questions | GPT-OSS 20B on CoreWeave | GPT-OSS 20B on Groq | 16 of 16 right | 0.4 s |
| Everyday chat and actions | GPT-OSS 120B on Groq | the same on BaseTen, then Cerebras | 77 of 80 right; in long conversations 72 of 72 | 0.3 s; about 1 s in JARVIS |
| Email and calendar | GPT-OSS 120B on Groq | the same on BaseTen, then Cerebras | 6 of 6 right | 0.3 s |
| Hard maths and science | GPT-OSS 120B on Crusoe | GPT-OSS 120B on Groq | 8 of 8 right | 1.8 s |
| Documents and pages | Kimi K3.2 Flash on Modal | DeepSeek V4.1 Flash on Cloudflare | 3 of 3 documents and 3 of 3 pages good | in the background, 10 to 46 s in all |
| Reading the screen and photos | Gemma 4 31B on ModelRun | Qwen 3.8 27B on Wafer | 8 of 8 right | 0.2 s |

These stay as they are, and don't use OpenRouter:

| Job | What does it | Cost |
|---|---|---|
| Hearing you | Whisper, on your laptop | Free |
| Speaking | Ryan (English) and Manohar (Hindi), Microsoft | Free |
| 3D and big builds | JARVIS, with Claude | Your Claude plan |
| Creating images | Not decided yet | – |

### What changed when we built it

**1. Documents and pages have their own model.** GPT-OSS 120B is good at maths and actions, but weak at long writing:

| Model | Words written (2,000 asked for) | Invented results? | Pages | Cost of one document |
|---|---|---|---|---|
| GPT-OSS 120B, on four hosts | 570 to 760 | No | Empty areas; one misleading chart | $0.001 to $0.002 |
| **Kimi K3.2 Flash** (Modal) | 2,450 | No | Complete, right numbers | $0.003 to $0.005 |
| **DeepSeek V4.1 Flash** (Cloudflare) | 2,235 | No | The richest, but took 50 to 110 s | $0.001 |
| Qwen 3.8 27B (CoreWeave) | 1,405 | On one page | Good, but one had invented figures | $0.005 |
| GPT-5.6 Luna (OpenAI) | 2,770 | No | One chart missing | $0.006 |
| GLM 5.3 (ModelRun) | 1,810 | Yes | Good | $0.007 |
| MiniMax M3.1 Flash (Fireworks) | 2,005 | Yes | Rich | $0.003 |

GLM 5.3 Flash gave no answer in time. Kimi and DeepSeek then each did two more documents and two more pages well.

**2. GPT-OSS 120B sometimes spoke its own notes** ("Reminder … … We need to…"). This happened only in longer conversations, after it had looked something up. On seven such requests, sent again and again:

| How the conversation was sent | Garbled answers |
|---|---|
| As it was, Groq | 38 of 63 |
| As it was, BaseTen | 0 of 126 |
| With older lookups folded into the question, and past replies marked as thought through, Groq | **0 of 98** |

JARVIS now sends conversations the last way. It also checks the first words before they are spoken, and asks the next host if they look garbled.

**Full conversations after the fix** (36 requests, twice on each host, tools replaced by stand-ins):

| Host | Right | Garbled | First words, usual |
|---|---|---|---|
| Groq | 72 of 72 | 0 | 0.9 to 1.0 s |
| BaseTen | 71 of 72 | 0 | 1.6 to 1.7 s |
| Groq failing halfway, then BaseTen | 23 of 23 | 0 | 1.4 to 1.5 s |

Groq stays the main host because it's quicker. BaseTen is the first backup because it was cleaner than Cerebras and costs about a quarter as much as Groq.

### Why these models

- **GPT-OSS 20B** is small, fast and very cheap. In our tests it got Hindi reminder times wrong every time, so it gets only simple questions, never Hindi or actions.
- **GPT-OSS 120B** is the strongest of the three for actions, and very fast on Groq. On Cerebras, now the second backup, it got 40 of 40 everyday actions right, at 0.6 s.
- **Gemma 4 31B** can see images, which the GPT-OSS models can't. Google made it, but it runs on other companies' servers, so Google doesn't get the pictures.
- **Not chosen:** Gemini 3.1 Flash-Lite. It did well in the tests, but it runs only on Google's hosts, which may keep some requests.

## What one request costs

A normal request for each job, with OpenRouter's fee included:

| Job | Tokens in | Tokens out | One request | 100 requests |
|---|---|---|---|---|
| Quick question | 2,500 | 200 | ₹0.01 | ₹1 |
| Everyday chat or action | 6,400 | 300 | ₹0.23 | ₹23 |
| Email or calendar | 8,000 | 400 | ₹0.29 | ₹29 |
| Heavy work: hard maths | 15,000 | 3,000 | ₹0.15 | ₹15 |
| A document or a page | | | ₹0.30 to ₹0.60 (measured) | ₹30 to ₹60 |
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
| The most your key allows ($20 a month) | about ₹1,980 a month |

What keeps the bill under control:

- **Prepaid credit:** you can only spend what you've bought, as long as automatic top-up is off in your account.
- **Key limit:** your key is limited to **$20 a month**, which is about ₹1,980. With the planned cloud server (about ₹2,250), the total stays under your ₹5,000 limit.
- **JARVIS warns you** when $2 is left, and again at $0.50.

## Your data

**Your rule:** private data goes only to hosts that keep nothing.

- OpenRouter has a setting for this, "zero data retention". JARVIS sends it with **every** request, because your memories can be part of an ordinary question too.
- **Google's hosts are not used at all.** They're allowed under that setting, but they may keep requests flagged by safety checks for up to 90 days. JARVIS names its hosts one by one, so a request can't go there.
- **OpenRouter itself** says it doesn't store the text of requests or answers by default. The exceptions are if you switch logging on, or if a child-safety check flags something. It does keep the time, model, token count and cost.
- **If none of our hosts is free,** JARVIS will say so, and won't send your data anywhere else.
- **The honest limits:** the text leaves your laptop for a moment, because the host must read it to answer. And "keeps nothing" is the hosts' promise, as listed by OpenRouter. We can't check it ourselves.

**Settings to check in your OpenRouter account**

1. Input and output logging: **off**.
2. Privacy: choose **"ZDR only"**, which also blocks Google's hosts.
3. Automatic top-up: **off**.
4. Key limit: **$20 a month** (done).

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
| Crusoe | 0.05 | 0.25 | 0.2 s | No | **Main** for hard maths |
| DigitalOcean | 0.06 | 0.42 | 0.4 s | No |  |
| PrimeIntellect | 0.067 | 0.144 | 0.4 s | No |  |
| BaseTen (us) | 0.077 | 0.385 | 0.2 s | No |  |
| BaseTen | 0.077 | 0.385 | 0.2 s | No | First backup for everyday, email, calendar |
| Google | 0.09 | 0.36 | 0.3 s | May keep some for safety checks |  |
| Parasail | 0.1 | 0.75 | 0.3 s | No |  |
| Chutes | 0.12 | 0.5 | 2.0 s | No strict promise |  |
| SambaNova | 0.14 | 0.95 | 0.8 s | No |  |
| Amazon Bedrock | 0.15 | 0.6 | 0.5 s | No |  |
| Parasail (fast) | 0.15 | 0.75 | 0.3 s | No |  |
| Amazon Bedrock (eu-west-1) | 0.18 | 0.7 | 0.6 s | No |  |
| Groq | 0.33 | 0.71 | 0.1 s | No | **Main** for everyday, email, calendar |
| Cerebras | 0.35 | 0.75 | 0.1 s | No | Second backup |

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

### Documents and pages

Prices on the hosts we use; both promise to keep nothing.

| Model | Made by | Host | In | Out |
|---|---|---|---|---|
| Kimi K3.2 Flash | Moonshot AI | Modal | 0.30 | 1.20 |
| DeepSeek V4.1 Flash | DeepSeek | Cloudflare | 0.15 | 0.12 |

## Problems found, and what JARVIS does

| Problem | What JARVIS does |
|---|---|
| GPT-OSS 120B on Groq sometimes sends an empty setting as "null", and Groq refuses the request (3 in 100) | Accepts it, or asks the next host |
| GPT-OSS 20B is weak at Hindi and actions | Sends those to the 120B model |
| A host is down or slow | Goes to the backup host |
| Credit is nearly finished | Tells you early, and clearly |
| GPT-OSS 120B speaks its own notes in long conversations | Sends the conversation in another form, and checks the first words |

## Not tested yet

- Real voice use in JARVIS. That's your live test.
- **Hindi:** the answers are right and in male forms, but some sentences sound stiff. Listen for this in the live test.
- **Slow moments:** once, for a minute or two, every host took 5 to 14 s. We don't know why. It was back to about 1 s soon after.
- Creating pictures. No model has been chosen.

With so few test questions, a difference of one or two answers proves little.

## Sources

- [OpenRouter models and prices](https://openrouter.ai/api/v1/models)
- [OpenRouter's list of hosts that keep nothing](https://openrouter.ai/api/v1/endpoints/zdr)
- [Zero data retention, and what Google's hosts may keep](https://openrouter.ai/docs/guides/features/zdr) (read through search results)
- [OpenRouter fees and logging](https://openrouter.ai/docs/faq) (read through search results)
- [Dollar to rupee rate](https://open.er-api.com/v6/latest/USD): ₹93.77 to the dollar
- Our own tests on 31 December 2026, with made-up data
