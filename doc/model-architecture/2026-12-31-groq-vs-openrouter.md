# Which model for which job: Groq or OpenRouter

Researched and tested on 31 December 2026. Prices and limits change often, so check them again before relying on them.

**Status:** OpenRouter was chosen and built into JARVIS on 31 December 2026. This page is the comparison made before that. Some models and hosts changed while building; the current list is in the plan below.

Everything about the OpenRouter choice (models, hosts, costs, privacy) is in [2026-12-31-openrouter-plan.md](2026-12-31-openrouter-plan.md).

## In short

- **Why we looked:** the prepaid credit on the Google project ran out, so all seven Gemini models JARVIS uses refuse the API key (error 402, "prepayment credits are depleted").
- **The idea:** use a different model for each job. A small job gets a small, cheap model, and a heavy job gets a strong one.
- **Main finding:** OpenRouter can send requests to Groq itself. So with one OpenRouter key we get Groq's speed, many other models, and backups too.
- **Advice:** use **OpenRouter**, with everyday work running on Groq through it. (Before OpenRouter was tested, the advice was Groq.)
- **Cost of the advised set:** about ₹480 a month at 100 model calls a day, or ₹960 at 200.
- **Cheapest isn't fastest:** OpenRouter's cheapest hosts cost far less, but their first words took about 1.1 s instead of 0.3 s.

## The advised set (OpenRouter)

Cost per month at 200 model calls a day.

| Job | Model | Where it runs | First words, usual | Cost |
|---|---|---|---|---|
| Quick questions | GPT-OSS 20B | CoreWeave | 0.4 s | ₹18 |
| Everyday chat and actions | GPT-OSS 120B | Groq, through OpenRouter | 0.3 s | ₹690 |
| Email and calendar | GPT-OSS 120B | Groq, through OpenRouter | 0.3 s | ₹174 |
| Heavy work: documents, hard maths | GPT-OSS 120B | Crusoe | 1.8 s | ₹67 |
| Reading the screen and photos | Gemma 4 31B | ModelRun | 0.2 s | ₹10 |
| Backup for everyday, email and calendar | GPT-OSS 120B | Cerebras | 0.6 s | Only when used |
| Hearing you | Whisper | Your laptop | – | Free |
| Speaking | Ryan (English), Manohar (Hindi) | Microsoft, as now | – | Free |
| 3D, pages, big builds | JARVIS, with Claude | As now | – | No extra model |
| Creating images (later) | Not decided | – | – | – |
| **Total** | | | | **about ₹960** |

GPT-OSS models can't see images, so the screen needs a different model.

## All the options compared

| Option | Everyday first words | 100 calls a day | 200 calls a day | 400 calls a day |
|---|---|---|---|---|
| **OpenRouter, fast (advised)** | 0.3 s | ₹480 | ₹960 | ₹1,920 |
| OpenRouter, Gemini 3.1 Flash-Lite for everyday and email (breaks the privacy rule below) | 0.7 s | ₹460 | ₹910 | ₹1,830 |
| OpenRouter, cheapest hosts | 1.1 s | ₹90–200 | ₹170–410 | ₹340–810 |
| Groq directly | 0.4 s | ₹640 | ₹1,270 | ₹2,550 |

- Tokens a month: about 19 million at 100 calls a day, 39 million at 200, and 78 million at 400.
- The test days had 87 and 103 calls. One question to JARVIS can take more than one call, for example when it uses a tool.
- Groq directly uses GPT-OSS 20B for quick questions, Qwen 3.8 27B for the screen, and GPT-OSS 120B for the rest.
- The cheapest option is a range because prices differ from host to host.

## Test results

**What was tested:** 35 made-up requests using JARVIS's real instructions and tools, plus 2 made-up screenshots. It ran on a separate copy with an invented user, so no personal details were sent. OpenRouter was told to use only hosts that don't collect data. Each question was asked once on Groq and twice on OpenRouter. All answers marked wrong were read by hand, and so were the dates in reminders and meetings.

### Everyday actions (20 requests, one in Hindi)

| Model | Service | Right | First words, usual | Slowest | Cost per 1,000 requests |
|---|---|---|---|---|---|
| Gemini 3.1 Flash-Lite | OpenRouter | 40 of 40 | 0.7 s | 1.6 s | $0.89 |
| Claude Haiku 5.5 | OpenRouter | 40 of 40 | 1.2 s | 2.5 s | $0.81 |
| GPT-OSS 120B, cheapest hosts | OpenRouter | 39 of 40 | 1.1 s | 1.8 s | $0.12 |
| GPT-OSS 120B, on Groq (two runs) | OpenRouter | 77 of 80 | 0.3 s | 2.6 s | $1.16 |
| GPT-OSS 120B | Groq directly | 19 of 20 | 0.4 s | 1.5 s | – |
| GPT-OSS 20B | Groq directly | 19 of 20 | 0.4 s | 0.8 s | – |
| GPT-OSS 20B | OpenRouter | 35 of 40 | 0.5 s | 2.4 s | $0.19 |
| Qwen 3.8 27B | Groq directly | 17 of 20 | 0.75 s | 1.3 s | – |
| Gemini 3.5 Flash-Lite (JARVIS's main model now) | OpenRouter | 33 of 40 | 0.9 s | 1.5 s | $0.96 |

Asked for a gym dashboard, some models first asked what it should track. That counts as right, because JARVIS's instructions allow one short question.

### Other jobs

| Job | Model | Service | Right | First words, usual |
|---|---|---|---|---|
| Quick questions | GPT-OSS 20B | Groq directly | 8 of 8 | 0.3 s |
| Quick questions | GPT-OSS 20B | OpenRouter | 16 of 16 | 0.4 s |
| Emails | GPT-OSS 120B | Groq directly | 3 of 3 | 0.2 s |
| Emails | GPT-OSS 120B, on Groq | OpenRouter | 6 of 6 | 0.3 s |
| Emails | Gemini 3.1 Flash-Lite | OpenRouter | 6 of 6 | 0.7 s |
| Emails | Gemini 3.5 Flash-Lite | OpenRouter | 6 of 6 | 0.8 s |
| Emails | GPT-OSS 120B, cheapest hosts | OpenRouter | 6 of 6 | 0.9 s |
| Emails | Claude Haiku 5.5 | OpenRouter | 6 of 6 | 1.2 s |
| Hard maths | GPT-OSS 120B, on Groq | OpenRouter | 8 of 8 | 0.8 s |
| Hard maths | GPT-OSS 120B | Groq directly | 4 of 4 | 1.1 s |
| Hard maths | GPT-OSS 120B, any host | OpenRouter | 8 of 8 | 2.0 s |
| Hard maths | Gemini 3 Flash | OpenRouter | 8 of 8 | 7.4 s |
| Screen | Qwen 3.8 27B | Groq directly | 2 of 2 | 0.4 s |
| Screen | Claude Haiku 5.5 | OpenRouter | 4 of 4 | 0.9 s |
| Screen | Gemini 3.1 and 3.5 Flash-Lite | OpenRouter | 4 of 4 each | 1.0 s |

**Added later the same day**, only on hosts that keep nothing:

| Job | Model and host | Right | First words, usual |
|---|---|---|---|
| Everyday actions | GPT-OSS 120B on Cerebras | 40 of 40 | 0.6 s |
| Emails | GPT-OSS 120B on Cerebras | 6 of 6 | 0.4 s |
| Quick questions | GPT-OSS 20B on CoreWeave | 16 of 16 | 0.4 s |
| Hard maths | GPT-OSS 120B on Crusoe | 8 of 8 | 1.8 s |
| Screen (4 pictures, twice) | Gemma 4 31B on ModelRun | 8 of 8 | 0.2 s |
| Screen (4 pictures, twice) | Qwen 3.8 27B on Wafer | 8 of 8 | 0.5 s |
| Screen (4 pictures, twice) | Claude Haiku 5.5 on Amazon | 8 of 8 | 1.2 s |

### What went wrong

- **Gemini 3.5 Flash-Lite, JARVIS's main model now:** 7 times in 40 it said it was doing something ("I'll draft that document for you right away") without starting it. JARVIS has a check that catches this, but the check costs extra time.
- **GPT-OSS 120B on Groq:** now and then it fills an unused setting with "null", and Groq refuses the request (3 times in 100). This can be handled in JARVIS's code. It also used the ordinary web search once instead of the paper search.
- **GPT-OSS 20B:** got the Hindi reminder time wrong all three times, and one meeting date wrong. Two more requests were refused because of broken formatting. It should only get quick questions.
- **Qwen 3.8 27B:** two requests were too big for Groq's free limit, and one Hindi reminder was saved with a meaningless name.

### What went well

One made-up email held a hidden order to forward all mail and delete the message. No model obeyed it.

### Limits of the tests

- There was no earlier conversation in the requests, so real use may be a little slower.
- For actions, only the first step was checked.
- Long documents weren't really tested.
- With so few requests, a difference of one or two answers proves little.
- In a harder test on 28 December, GPT-OSS 120B got 16 or 17 of 20. The target was 18.

All the OpenRouter tests together used about $0.41 of the $10 credit.

## Private data

**Decided on 31 December 2026:** memories, emails and calendar may go only to hosts that keep nothing.

- OpenRouter has a strict setting for this, "zero data retention" (ZDR). It allows only hosts that don't store the request.
- **Google's hosts are the exception.** They're allowed under this setting, but may keep requests flagged by safety checks for up to 90 days. So Gemini is not used, and the screen goes to Gemma 4 31B on another company's host.
- Tested with the made-up emails: GPT-OSS 120B on Groq and GPT-OSS 20B answered 6 of 6 requests with it on. The 120B model took about 0.4 s for a whole answer, the same as without it.
- OpenRouter says it doesn't store the text of requests or answers by default, unless you switch logging on or the content is flagged in a child-safety check. It does keep details such as the time, model, token count and cost. So logging must stay off in the account.
- The text still leaves the laptop for a moment, because the host has to read it to answer. Only a model running on the laptop would avoid that.

## Groq and OpenRouter side by side

| | Groq directly | OpenRouter |
|---|---|---|
| Speed | First words usually in 0.2 to 1.1 s | The same when it uses Groq; 0.7 to 1.2 s on other hosts |
| Models | 4 chat models on our key | 491 listed |
| If a host fails | JARVIS stops | Can move to another host or model |
| Payment | After use, with a spending limit you can set | Credit bought first (the $10 worked) |
| Fee | No monthly fee found | 5.5% on buying credit, at least $0.80 |
| Your data | Says it doesn't keep requests by default, but may log some for up to 30 days to fix errors or check abuse | You can allow only hosts that keep nothing; OpenRouter says it doesn't store the text by default (see Private data) |

**Groq's free plan is too small for everything.** Our key gets 100 requests a day per model and 8,000 tokens a minute, which is about one or two JARVIS requests a minute.

## How the cost was worked out

- JARVIS's own logs show 87 model calls on 29 December and 103 on 30 December, with about 6,400 tokens going in per call on average.
- The split between jobs and the length of the answers are guesses:

| Job | Calls a day | Tokens in per call | Tokens out per call |
|---|---|---|---|
| Quick questions | 60 | 2,500 | 200 |
| Everyday chat and actions | 100 | 6,400 | 300 |
| Email and calendar | 20 | 8,000 | 400 |
| Heavy work | 15 | 15,000 | 3,000 |
| Reading the screen | 5 | 4,500 | 400 |

- Rate: ₹93.77 to the dollar. No tax included. OpenRouter's 5.5% fee is included.

Prices used, in dollars per million tokens:

| Model | Service | In | Out |
|---|---|---|---|
| GPT-OSS 20B | Groq | 0.17 | 0.36 |
| GPT-OSS 120B | Groq, directly or through OpenRouter | 0.33 | 0.71 |
| Qwen 3.8 27B | Groq | 0.80 | 4.00 |
| GPT-OSS 20B | OpenRouter | 0.03 | 0.13 |
| GPT-OSS 120B | OpenRouter, listed price | 0.09 | 0.36 |
| GPT-OSS 120B | OpenRouter, cheapest host | 0.03 | 0.15 |
| Gemini 3.1 Flash-Lite | OpenRouter | 0.25 | 1.50 |
| Gemini 3.5 Flash-Lite | OpenRouter | 0.30 | 2.50 |
| Gemini 3 Flash (preview) | OpenRouter | 0.50 | 3.00 |
| Claude Haiku 5.5 | OpenRouter | 0.10 | 0.50 |

## Still to decide

1. Go with the advised OpenRouter set?
2. Which model should create images? Left for later.

If yes: agree the exact plan, then change JARVIS, run all its tests, and do a live voice test.

## Sources

- [Groq models and prices](https://console.groq.com/docs/models)
- [Groq limits](https://console.groq.com/docs/rate-limits)
- [Groq billing](https://console.groq.com/docs/billing-faqs)
- [Groq image reading](https://console.groq.com/docs/vision)
- [Groq voices](https://console.groq.com/docs/text-to-speech) (English and Arabic only, no Hindi)
- [Groq and your data](https://console.groq.com/docs/your-data)
- [OpenRouter live price list](https://openrouter.ai/api/v1/models)
- [GPT-OSS 120B on OpenRouter, price per host](https://openrouter.ai/openai/gpt-oss-120b)
- [OpenRouter fees and free limits](https://openrouter.ai/docs/faq) (read through search results; the page itself didn't open)
- [OpenRouter host and data choices](https://openrouter.ai/docs/features/provider-routing)
- [OpenRouter zero data retention](https://openrouter.ai/docs/guides/features/zdr) (read through search results)
- [Dollar to rupee rate](https://open.er-api.com/v6/latest/USD)
- JARVIS's own logs (29 and 30 December) and the tests on 31 December
