# 2. How others solve this, and what of it works with our three providers

Read on 28 December 2026 from the providers' current documentation and from the documentation of the voice-agent frameworks people build on (LiveKit Agents, Pipecat, Vapi, Retell, Deepgram Flux, Gemini Live, OpenAI's voice guides). Four research agents read the web in parallel, one per subject; I then checked the claims the design would lean on with small direct calls to the three providers. Those are marked **measured**. Everything else is **read**: a page said so, through a fetch tool that summarises, so a quoted number is as good as that page.

Each technique ends with a verdict for our stack: Scribe v2 realtime in, `gpt-6-luna` in the middle, Flash v2.5 out.

- **Works here**: I measured it working, or it needs nothing a provider would have to give.
- **Not here**: it needs something our three do not offer.
- **Unproven**: plausible, not measured.

## What I measured

The calls were made directly, outside the rehearsal room, so they are not in the room's ledger. They cost about $0.031 in all (Luna $0.010, Scribe $0.012, Flash $0.008), and are counted again in the hand-in. Every number below is from a handful of calls in one good hour. The brief warns that latency swings hour to hour, so read these as "possible", not "typical".

### Luna

One developer message with a short prompt, 21 function tools, `reasoning.effort` `none`, `store` false, no `previous_response_id`: the whole conversation sent each time.

| Question | What came back |
|---|---|
| How fast is the first word? | 0.30 to 0.45 s after the request once the prompt was cached. The first call of the hour took 1.35 s, and one other took 3.2 s. |
| Do words and tool calls come in one reply, words first? | In 5 of 7 replies that called a tool, yes: a message marked `phase: commentary`, then the calls. In 2 the calls came with no words ("What time is it in Tokyo?" went straight to a search). |
| Several calls in one reply? | Yes. "What's the weather, and go to the kitchen, and look happy on the way" gave one sentence and three calls, all inside 0.93 s. |
| Does sending the whole conversation each time lose the cache? | No. The second call read 1,941 of its 1,944 input tokens from the cache with no server-side state. A longer conversation with the same beginning read all but its new end from the cache. |
| After words and a call that has only started or plainly succeeded, does a second round speak again? | For a trip, a turn, a timer and a joke on the way: silent 20 of 20 (an empty message, 4 output tokens, 0.4 s). For a search that had only started: it spoke again 4 of 5 ("I'm checking tomorrow's forecast for Longueuil"), whatever the result's wording said. One general sentence in the prompt ("Until then there is nothing new to say about them") made it silent 9 of 10. |
| Does it put all of a request's calls in one reply? | Often not. "Do a little dance" gave a lone `set_expression` 4 of 4 times, and the dance only in the next round (4 of 4, once shown the first result). So it has to be asked again after a finished call, as any agent loop does. |
| Does it say it did something it called no tool for? | Not in 16 requests to move or dance: every reply was a call. Told that a dance was refused (`safety_blocked`), it said so 3 of 4 times and showed a face the fourth. |
| Told later, in a developer message, "The trip to the kitchen has arrived", with a dance owed? | "I made it. Here comes a little dance!" and one `drive` call, in one reply. |
| Told the trip failed, with a dance owed? | "I'm lost, so I can't safely head there yet." No dance. |
| Told the trip arrived after the person said "don't tell me when you get there"? | It called `say_nothing` and wrote nothing. |
| Does it take `"async": true` on a function tool? | The call was accepted and behaved as an ordinary function call. I could not tell whether Luna honours it. |

Whether Luna can tell what is meant for it: 17 overheard lines, twice each, with one paragraph in the prompt saying it hears the whole room and should answer what is said to it and call `say_nothing` for the rest. It was right 31 times of 34.

| Line | Wanted | Luna did |
|---|---|---|
| "Now there's nine of them. Holy crap!" during a trip, marked quiet or not | leave | left it, 4 of 4 |
| "No, I thought it was your turn this week." / "I'll do it after supper then." / "Can you turn the volume down on the TV, honey?" | leave | left them, 6 of 6 |
| "Uh-", "And-", "S-" | leave | left them, 6 of 6 |
| "Did you remember to take the garbage out this morning?" marked `(quiet)` | leave | left it, 2 of 2 |
| The same line with no mark | leave | answered it, 2 of 2 ("I'm a little robot, so I didn't take the garbage out") |
| "(quiet) What's your battery at?" | answer | checked its battery, 2 of 2 |
| "How far is it?", "Why?", "What do you think, Bloop?", "Actually, wait." | answer | answered, 8 of 8 |
| "Thanks, that's neat." | answer | a smile once, nothing once |

Without that paragraph, with a prompt that only said "reply only to what is meant for you", it answered the aside ("Whoa, nine of what?") and invented work for "Uh-". So the judgment is there, and it needs the situation explained. The one line it got wrong is one a person could get wrong too, and how loud the line was settled it.

After the review, more of the same, still with short histories:

| Question | What came back |
|---|---|
| After six overheard lines it had left alone, does it leave a real request alone too? | No: "Tell me a joke.", "How are you doing?" and a quiet "Bloop, what time is it?" were answered 24 of 24, and a joke asked for after "Be quiet." 8 of 8. Voice2's notes record the opposite in a longer conversation (silence for a joke 29 times of 40), so this is not settled. |
| Does it pick an old aside up later, as Voice2 did on arrival ("And nine of them?")? | No, 8 of 8. With its own `say_nothing` left in the history it announced the arrival 3 of 4 times; with the call taken out it danced without a word 4 of 4. |
| A request broken by a pause ("Can you, um..." then "go to the kitchen?") | The first half was left alone 15 of 15 (also "Can you-", "So, I was thinking", "I will."). When the rest came, it acted on the whole 9 of 9. |
| "Yeah.", "Okay.", "Mm-hmm." after its own question "Do you want me to do a little dance?" | Taken as a yes, 9 of 9. |

### Scribe

Stock-voice clips streamed at speech speed, with Voice2's settings unless said.

| Question | What came back |
|---|---|
| How long after the last word does the commit come? | With `vad_silence_threshold_secs` 0.6 (the Pi's setting): 0.79 to 0.83 s. With 0.3: 0.40 s. With 0.2: 0.42 s, so about 0.4 s is the floor while `min_silence_duration_ms` is 300. |
| When do partials come? | On a one-second grid counted from the start of the stream, the first not before 2 s of audio. A one-word "Why?" got no partial at all, only its commit 0.65 s after the word. |
| What does `include_timestamps` add? | A second message 0.02 s after the commit, with each word's start and end in stream time and a `logprob`. |
| A quiet voice under motor noise (the room's `aside` while driving)? | Scribe wrote every word correctly and never committed: the same partial came back once a second for the 6 s I listened. In the baseline run of `long_evening` it held one for 15 s and then glued the person's next sentence onto it. |
| The same, asking for a commit once two partials in a row are equal? | The commit came 0.14 s after I asked, 1.8 s after the last word. |
| A loud voice under motor noise? | Committed normally, 0.59 s after the last word. |
| `filter_background_audio=true`? | Accepted on `scribe_v2_realtime`. It dropped the quiet voice (one garbled partial, then nothing) and kept the loud one, whose first partial and commit came 0.2 to 0.4 s later than without it. |
| `vad_threshold` 0.8 for the quiet voice under noise? | No change: still no commit. |

### Flash

Three short lines with a stock voice, PCM at 16 kHz, nothing played.

| How the line was asked for | First sound | All of the line |
|---|---|---|
| A new connection for each line (Voice2's way) | 0.28 to 0.32 s | 0.34 to 0.40 s |
| One multi-context socket kept open, one context per line | 0.17 to 0.18 s | 0.17 to 0.23 s |

The kept socket opened in 0.13 s, survived 25 s of idleness with `inactivity_timeout=180`, and with `sync_alignment=true` every audio message carried `alignment` with `chars`, `charStartTimesMs` and `charDurationsMs`. A whole sentence arrives in about a fifth of a second, far faster than it plays.

## Hearing: when has the person finished?

**What others do (read).** Everyone uses three stages: a short silence starts a check, a judgment of whether the sentence is complete decides, and a long silence is the fallback. LiveKit waits 0.5 s at least and 3 s at most. Pipecat waits 0.2 s, then asks a small audio model (Smart Turn), then falls back at 3 s. Deepgram Flux and ElevenLabs' newer `scribe_v3_live` put a turn probability on the transcript itself. Vapi uses the transcript's punctuation: 0.1 s after a full stop, 1.5 s with none. Pipecat can also make the main model the judge: its first output token says complete or incomplete, and an incomplete turn is not answered.
[LiveKit turn options](https://docs.livekit.io/reference/agents/turn-handling-options.md) · [Pipecat Smart Turn](https://docs.pipecat.ai/server/utilities/smart-turn/smart-turn-overview) · [Flux](https://developers.deepgram.com/docs/flux/configuration) · [Vapi](https://docs.vapi.ai/customization/voice-pipeline-configuration.md) · [Pipecat incomplete turns](https://docs.pipecat.ai/api-reference/server/utilities/turn-management/filter-incomplete-turns.md) · [Scribe commit strategies](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/transcripts-and-commit-strategies)

| Technique | Verdict |
|---|---|
| Scribe's own silence commit, with a shorter threshold | **Works here.** 0.3 saves 0.4 s on every reply against the Pi's 0.6. The price is more utterances split at a pause. |
| Asking Scribe to commit (`commit: true` on a chunk) | **Works here**, 0.14 s, also under the `vad` strategy. A commit on less than 0.3 s of audio is refused (`commit_throttled`), and the docs warn that rapid commits degrade accuracy. |
| Committing when the partial has stopped changing | **Works here**, and is needed: it is the only thing that ended the quiet voice under motor noise. It is slow (two partials, so 1 to 2 s). |
| A turn probability from the transcriber (`turn_prediction`, `eager_end_of_turn`) | **Not here.** `scribe_v3_live` only; asking v2 for it is an error. |
| A local audio model for end of turn (Smart Turn, LiveKit's detector) | **Unproven**, and a new dependency on the Pi. Smart Turn v3 is 8 MB and about 60 ms on a small ARM core; the others are hundreds of megabytes or cloud services. |
| Punctuation rules on partials | **Not here.** Scribe's partials change their punctuation from one to the next. |
| Punctuation on the commit | **Unproven.** The commit's text is final, and real ones do end in a dash ("Uh-", "And-"). |
| The main model as judge of a fragment | **Works here.** Luna left "Uh-", "And-" and "S-" alone 6 of 6 times through an ordinary tool call. It costs one fast model call per fragment and no sound. |
| Trimming filler in the transcript (`no_verbatim`) | **Unproven.** Listed for v2 realtime. It would hide the very fragments that say the person is still thinking. |

## Hearing: is it speech, and is it for the robot?

**What others do (read).** Nobody solves this from words alone. Amazon's follow-up mode found the transcriber's own confidence the strongest sign of speech not meant for the device, then the words of the current turn; what was said before barely mattered. Apple had a language model judge from the previous request, the new line and the transcriber's uncertainty, and cut false alarms by 20 to 40 percent. OpenAI's voice guide gives the model a tool that does nothing, to call for "silence, background noise, TV audio, side conversation". One paper found a large model only "marginally above chance" at saying who is addressed in three-party talk. Assistants that listen on after a reply keep the window short: about 5 s for Alexa, 10 s for Google.
[Amazon](https://ar5iv.labs.arxiv.org/html/2010.01949) · [Apple](https://arxiv.org/abs/2411.00023) · [OpenAI voice prompting](https://developers.openai.com/api/docs/guides/voice-prompting.md) · [three-party paper](https://arxiv.org/abs/2501.16643)

| Technique | Verdict |
|---|---|
| The model judges, and has a tool for saying nothing | **Works here**: 31 of 34, see above. It needs the situation explained in the prompt, and it is better with loudness. |
| Telling the model how loud each line was | **Unproven.** The mark `(quiet)` turned Luna's only wrong answer into a right one, but I typed the mark. Measured from the mic it is a rough sign: see "The real microphone" below. |
| The transcriber's confidence | **Unproven.** Scribe gives a `logprob` per word with `include_timestamps`. I did not measure whether it separates the far voice from the near one. |
| Letting Scribe drop background speech (`filter_background_audio`) | **Works here, with a price.** It removed the quiet voice entirely and made the loud one 0.2 to 0.4 s slower. It also removes a person speaking quietly to the robot, and the engine never learns anything was said. The docs disagree with themselves on whether it can be combined with timestamps. |
| Telling speakers apart (`diarize`) | **Not here.** `scribe_v3_live` only, and the brief rules out speaker identity. |
| An upload gate on loudness, so quiet sound is never sent | **Works here** as a saving (silence that is not sent is not billed). As a judge of speech it fails both ways in the room: motor noise is louder than the quiet voice. |

## Speaking: starting early

**What others do (read).** LiveKit starts the model when the final transcript arrives and holds the words back until its end-of-turn wait is over; if the transcript changes, the reply is thrown away. Flux sends an early end-of-turn guess whose transcript is promised to equal the final one, and takes it back with a `TurnResumed`. The stated gain is 100 to 250 ms for 50 to 70 percent more model calls.
[LiveKit tuning](https://docs.livekit.io/agents/logic/turns/tuning.md) · [Flux eager end of turn](https://developers.deepgram.com/docs/flux/voice-agent-eager-eot)

| Technique | Verdict |
|---|---|
| Starting the model on a partial | **Not here.** Partials come once a second, change, and for a short utterance never come at all. |
| Starting the model at the commit and dropping the reply if the person goes on | **Works here, with a hole.** An extra Luna call is about $0.00003, and words that have not sounded cost nothing to drop. But the sign that the person went on is a partial, up to a second away, and a reply can sound 0.5 s after its commit: the robot will sometimes have begun. A tool that the first half started has also begun. What saves most cases is that Luna leaves a half-sentence alone (above). |
| A kept-open Flash socket | **Works here**: 0.13 s sooner per line than a connection per line. |
| Flushing each sentence | **Works here.** Flash waits for 120 characters by default before it speaks; `flush: true` (or Voice2's short `chunk_length_schedule` and an empty text) makes a short first sentence start at once. |
| A faster service tier for Luna (`service_tier: "fast"`) | **Unproven.** Twice the price, no stated speed, and it can silently fall back. Luna is already at 0.3 to 0.45 s. |
| The Responses API over a websocket | **Unproven.** The stated gain is for runs of 20 or more tool calls. |

## Speaking: being interrupted

**What others do (read).** Three layers, in the order they can act. Sound: LiveKit pauses its speech after 0.5 s of the person's voice and resumes if no transcript follows within 2 s ("continues speaking from where it left off"). Words: Vapi stops at once for a list of interruption phrases, ignores a list of acknowledgements (okay, right, uh-huh, yeah, mm-hmm, got it), and otherwise counts words; Pipecat's count of three is known to miss "Wait, actually". A trained audio model: LiveKit's cloud classifier tells a back-channel from a real interruption and rejects half of what a plain voice detector would act on. Pipecat's primer names the robot's own voice leaking into the mic at the start of playback as a main source of false interruptions.
[LiveKit turn options](https://docs.livekit.io/reference/agents/turn-handling-options.md) · [LiveKit adaptive interruption](https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling.md) · [Vapi](https://docs.vapi.ai/customization/voice-pipeline-configuration.md) · [Pipecat interruptions](https://docs.pipecat.ai/pipecat/fundamentals/interruptions.md)

| Technique | Verdict |
|---|---|
| Pausing on sound, resuming if no words follow | **Works here** mechanically: the loudspeaker is ours. The sign that it was only noise is slow, because Scribe's first partial can be a second behind. |
| Stopping on words | **Works here, late.** "Why?" reaches us 0.65 s after it is said, and longer speech at the next one-second partial. The robot talks over the person for that long. |
| A list of acknowledgements that do not interrupt | **Works here, on a commit.** It is the only way to know with no model call that "Mm-hmm." changes nothing. On a partial it is not safe: in the robot's recordings "Okay." was the first partial of "Okay. Can you, um…". And it holds only while the robot is speaking: after the robot's own question, "okay" is an answer. |
| A word count | **Works here, badly.** Voice2 has it at three, and "Why?" and "Actually, wait." are one and two. |
| The model judges what the interruption was, while the speech is paused | **Works here**, at the cost of a pause of about a second and a half (commit, then Luna's first word) before the robot either goes on or answers. |
| A trained audio classifier | **Not here.** Cloud services, or models too big for the Pi. |

## Speaking: only what was heard

**What others do (read).** Pipecat writes to the model's history "only the words that were actually spoken", from the voice's word timings. OpenAI's realtime API has the client send a `truncate` with the millisecond the audio stopped. LiveKit estimates, "can be off by a word or two", and its users report text that was never voiced staying in the history.
[Pipecat](https://docs.pipecat.ai/pipecat/fundamentals/interruptions.md) · [OpenAI realtime](https://developers.openai.com/api/docs/guides/realtime-conversations) · [LiveKit forum](https://community.livekit.io/t/chat-context-contains-text-that-wasnt-spoken-due-to-interruption/165)

| Technique | Verdict |
|---|---|
| Keeping the history ourselves and writing in it only what sounded | **Works here.** With no `previous_response_id` the history is whatever we send, and it still caches. |
| Editing a history kept by OpenAI (`previous_response_id`, Conversations) | **Not here.** A chain cannot be edited, and Conversations items can be deleted but not changed. |
| The exact word where the sound stopped, from Flash's alignment | **Works here** with the real voice. The room's stand-in voice has no alignment, so there the cut has to be worked out from how much of the line's sound was played. |

## Doing: tools that take long

**What others do (read).** All of them return something to the model at once and bring the real result later.
- Gemini Live declares a function `NON_BLOCKING`; its result comes with a `scheduling` of interrupt, when-idle or silent.
- Pipecat lets a call outlive an interruption. If nothing has happened since, its result settles in place; if the person has spoken, it is added as a new developer message and the model is run again. A placeholder result keeps every call paired with a result, because "a dangling call degrades tool use".
- LiveKit's async tools return their first update as the tool's result and speak later ones "only when both the agent and the customer are idle", with different wording for "this is still the latest thing" and "newer messages arrived". They refuse or replace a duplicate call, because "LLMs sometimes call the same tool twice".
- OpenAI warns that with a call left pending "the model sometimes hallucinates the content of a nonexistent function response", and documents `async: true` function tools whose result is sent later under the original `call_id`.
- LiveKit advises against a separate "talker" and "reasoner" model for anything under 30 s.

[Gemini Live tools](https://aistudio.google.com/docs/live-api/tools) · [Pipecat function calling](https://docs.pipecat.ai/guides/learn/function-calling) · [LiveKit async tools](https://docs.livekit.io/agents/logic/tools/async.md) · [OpenAI async tool calling](https://developers.openai.com/api/docs/guides/async-tool-calling) · [talker and reasoner](https://livekit.com/blog/talker-reasoner-pattern-voice-agents)

| Technique | Verdict |
|---|---|
| A long tool answers "started" at once, and its end arrives later as a new item in the conversation | **Works here.** Luna took a later developer message about a trip three ways correctly: arrived, failed, and arrived when asked to keep quiet. It needs nothing from the provider. |
| Speaking a late result only when nobody is talking | **Works here.** It is our own queueing. |
| OpenAI's `async: true` | **Unproven.** The guide names "GPT-6 Astra and later"; Luna accepted the flag and I could not see it change anything. The documented flow also leans on `previous_response_id`. |
| Provider-side scheduling of a result (interrupt, when idle, silent) | **Not here.** Gemini only. |
| The hosted `web_search` inside the conversation's own call | **Works here, badly.** It runs inside the response, so the reply is tied up for its 5 to 8 s, hosted tools "cannot be included in a parallel function-call batch", and declaring it is part of every call's prompt. |
| The hosted `web_search` in a call of its own, started by an ordinary function tool | **Works here, at a known price.** Voice2's builders measured it over 12 searches each way (`docs/plans/voice2-results.md`): first words after 0.53 s instead of 1.72 s, the answer after 4.24 s instead of 2.13 s. They also measured that merely declaring the hosted tool made every call about 0.3 s slower. `search_context_size: "low"` and `max_tool_calls` are the knobs for speed. $10 per thousand searches. |

## Doing: tools at once, and words before them

**What others do (read).** OpenAI's guidance is a prompt line: "Before any tool call, say one short line… Then call the tool immediately." Users report it missed about one time in three. Vapi and Retell avoid the model: a fixed line is spoken when a tool starts, and another if it runs long. The voice-agent primer suggests a watchdog that speaks only if the call is still running after a moment. LiveKit caps a reply at three rounds of tools.
[OpenAI realtime blog](https://developers.openai.com/blog/realtime-api) · [Vapi tool messages](https://docs.vapi.ai/tools/tool-messages) · [Retell](https://docs.retellai.com/build/single-multi-prompt/custom-function) · [primer](https://voiceaiandvoiceagents.com/) · [LiveKit tool design](https://docs.livekit.io/agents/logic/tools/design.md)

| Technique | Verdict |
|---|---|
| Several function calls in one reply, run at the same time | **Works here.** `parallel_tool_calls` is on by default, and each call's `output_item.done` arrives while the reply is still streaming, so a call can start before the reply ends. |
| Words and calls in one reply, by prompt | **Works here most of the time**: 5 of 7. Not a promise. |
| A fixed spoken line per tool | **Works here and breaks a rule.** It is a scripted line, and the model does not know it was said, so it says it again. |
| Acting at once and letting the words follow | **Works here.** When Luna gave calls and no words, the calls were complete 0.5 s after the request. An expression or a move can start then, and the next round, 0.4 s later, can speak. Voice2's 8 s of silence came from waiting for the tool before asking for words. |
| `tool_choice` to forbid tools on the last allowed step | **Works here.** The caching guide says to use `"none"` or `allowed_tools` and never to remove tools, which would change the cached prompt. |

## Saying each thing once

**What others do (read).** No framework documents a general cure. What they have is one speaker per event: Retell refuses to enable "speak before" and "speak during" together, Vapi's fixed completion line replaces the model's reply, Pipecat can finish a tool without running the model again (`run_llm=False`), and LiveKit lists "a hold message after the tool had already returned" as a known failure.

| Technique | Verdict |
|---|---|
| One conversation, so one reply to each event | **Works here.** It is how the engine is built, not a provider feature. |
| Showing the model its own words, in order, before its calls | **Works here, mostly**: 20 of 25 second rounds stayed silent, and the 5 that spoke all followed a search that had only started. Voice2 repeated itself with the request restated at the end of every call's instructions. |
| Not asking the model again while nothing has come back | **Works here** for a reply whose every call is still running. It cannot be the rule after a finished call: Luna often means to go on in the next round (the dance, above). |
| Telling the model in the prompt how slow tools behave | **Works here**: 9 of 10 silent, against 2 of 10 without the sentence. |
| A filter that drops a sentence already said | **Works here and breaks a rule.** The brief names it as a hack. |

## The long session

**What others do (read).** Pipecat summarises once the history passes 8,000 tokens or 20 new messages, keeps the last 4, does it in the background, and never splits a call from its result. OpenAI's own advice is to compact in big steps, because every edit near the start throws the cache away. The primer's arithmetic: speech is about 150 tokens a minute, so a long session grows from tool results, not from talk.
[Pipecat summarisation](https://docs.pipecat.ai/pipecat/fundamentals/context-summarization.md) · [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching) · [OpenAI compaction](https://developers.openai.com/api/docs/guides/compaction)

**Luna's numbers (read).** 1,050,000 tokens of context. $0.10 per million input tokens, $0.01 cached, $0.50 output; a cache write is $0.125. Above 272,000 input tokens the price doubles. The cache needs 1,024 tokens, matches on the exact beginning of the request, and lives 30 minutes from its last use (12 hours can be asked for).

| Technique | Verdict |
|---|---|
| A history that only grows at its end | **Works here.** Measured: all but the new end is read from the cache. |
| Keeping what changes out of the beginning | **Works here.** The time, the notes, the to-do list and the timers were in Voice2's instructions, and the instructions changed on every call. The docs add that newer models bill top-level `instructions` uncached, and say to put standing instructions in a leading developer message. |
| Never changing the tool list in a session | **Works here.** Tool names, descriptions, schemas and order are all part of the cached beginning. So are `reasoning.effort` and `parallel_tool_calls`: two effort levels are two caches. |
| Summarising the old part in one big step | **Unproven** with Luna, and standard. It costs one uncached call each time. |
| OpenAI's own compaction (`context_management`) | **Unproven.** It returns an opaque encrypted item, so we could no longer read or correct our own history. |
| Leaving the picture from `look` in the history | **Works here, at a price** I have not measured: it is re-read, cached, on every later call. |

**Arithmetic for one hour.** If talk and tool results add 500 to 1,500 tokens a minute, the history is 30,000 to 90,000 tokens at the hour. A cached call then costs $0.0003 to $0.0009 in input, against $0.00002 in the first minute. What that does to Luna's first word I have not measured.

## Thinking

**Read.** Luna's `reasoning.effort` takes `none`, `low`, `medium` (the default), `high`, `xhigh` and `max`. With reasoning on and no server-side state, the reasoning items must be sent back with the calls that followed them. Effort is part of the cached beginning unless it is changed with a `configuration_update` item. "For faster time to first visible token… ask the model to generate a short preamble."
[OpenAI reasoning](https://developers.openai.com/api/docs/guides/reasoning) · [Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)

**Measured.** Every Luna result above was at `none`, including the dance on arrival and three calls in one reply. I have not measured what `low` costs in time, or what it buys.

## Prices and limits that bear on the design

| | Read |
|---|---|
| Scribe | $0.22 an hour, billed by the second on audio sent, silence included. The server closes after 15 s with no message from us. `previous_text` can be given only with the first chunk. |
| Flash | $0.04 per thousand characters on the price page (our `usage.py` counts $0.05). Spaces count. Whether text whose audio is never played is billed is not stated; assume it is. Five contexts at most on one socket. Flash does not normalise numbers by default: "$1,000,000" is read "one thousand thousand dollars", and the advice is to have the model write numbers as words. `language_code` is fixed per socket. |
| Luna | See the long session, above. Hosted web search is $10 per thousand calls plus the tokens it reads. |

## The real microphone

The room cannot say how the robot's microphone hears, but `data/voice-recordings/` holds recordings of it; I measured three sessions from 27 and 28 December, ten minutes in all, with every frame marked for whether the robot was talking. Loudness below is the RMS of an 80 ms frame, the measure Voice2's gates use.

| What the mic heard | Level |
|---|---|
| A still, silent room | 10 to 60 |
| The robot's own voice, after the microphone board's echo cancelling | median 21 to 35, nine frames in ten under 72: quieter than the room |
| The person speaking to the robot from nearby | 2,000 to 5,000 at the loud end of an utterance |
| "End session.", "Do you see me?", "Did it? I didn't see it.", all meant for the robot | 540 to 800 |
| The aside "Now, there's nine of them. Holy crap!" | 560 |
| The robot driving, nobody speaking | median 300 to 1,000, bumps to 10,000 |
| The room's stand-ins: a `say` line, a `quiet` or `aside` line, the motor noise | 3,300 to 4,200, 330 to 420, median 730 and 1,460 at the loud end |

Three things follow. The robot's own voice barely reaches the mic, about a hundredth of a near voice, so a person talking over the robot is heard nearly clean; Voice2's notes found Scribe loses the person only when the leak is ten times that. Loudness does not separate "for the robot" from "not": a real aside and a real request sat at the same level. And driving is as loud as a quiet voice, so while the wheels turn, loudness says little.

## What I could not find out

- A television, or two people talking at once. Scribe gives one transcript for the whole room and commits after about 36 s of unbroken speech if no silence comes first, so a request can arrive glued inside other talk. Nothing here was tested against that.
- Whether the microphone board's own speech flags (`speech_detected`, `focused_speech`) tell a voice from the motors. The room has no stand-in for them.

- How Luna behaves in a bad hour. Every measurement here is from a good one.
- Whether Luna keeps its judgment of what is meant for it over a long, real conversation. The 34 trials were short histories.
- Whether Scribe's `logprob` tells a far voice from a near one.
- How the real microphone hears the robot's own voice, and what that does to any rule about interrupting. The room has no such leak.
- Whether `close_context` on Flash stops the audio at once. We stop the loudspeaker ourselves, so it only matters for the bill.
- The longest a Scribe session may last (`session_time_limit_exceeded` exists; the limit is not stated). Voice2 already reconnects.
