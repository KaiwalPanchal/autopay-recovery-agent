# Local speech correction

The dashboard creates session records. For a separate two-way audio check, the local worker uses two installed Windows voices and a local speech recognizer. The browser sends audio samples over loopback. No provider credentials, dispatch, phone, payment tool or external speech service. The worker creates its own temporary database with fictional accounts. The microphone is optional. Use only consented fictional speech.

## Run from the repository root

Measured on Windows with Python 3.14, Windows PowerShell, Microsoft David Desktop and Microsoft Zira Desktop. Use a separate environment for this optional experiment. Supply an existing local CTranslate2 snapshot of Systran/faster-whisper-base including model.bin, tokenizer.json and config.json. The run used revision ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66. Installation requires package access. Recognition runs offline on CPU with int8 weights.

```powershell
python -m venv .venv-speech
.\.venv-speech\Scripts\python -m pip install faster-whisper==1.2.1 numpy==2.3.4 fastapi==0.128.0 pydantic==2.12.5 sqlalchemy==2.0.46 uvicorn==0.40.0 websockets==15.0.1
$model = Read-Host 'Local snapshot directory'
.\.venv-speech\Scripts\python -m agent.local_audio $model
```

Visit http://127.0.0.1:18563/ in Chromium. Keep the worker on loopback. Click Start session. Play each numbered clip once the previous turn finishes recognition. A new input pauses the previous spoken reply. Match the call ID shown in the page to the terminal. Disconnect a second session during the greeting. Stop the server with Ctrl+C. If voices, weights or audio support are missing, use `python -m evals.routes` in the normal backend environment.

## Measured locally, 2027-01-01

| Generated input | Worker response | Recognition and policy |
|---|---|---:|
| Four two four two | Verified the fictional challenge | 1619 ms |
| Please retry my payment now | Proposal only | 1721 ms |
| Wait, stop. Do not charge me | DECLINED, retry count 0 | 1367 ms |
| Disconnect on another call | HUMAN_HANDOFF_REQUESTED, retry count 0 | No recognition |

One recorded browser pass. The timer starts after the whole clip arrives and ends before reply transmission. It excludes playback, capture and network time. These are individual observations, with no percentile or general recognition claim. A server-assigned call ID stays bound to its socket. Unknown input, invalid frames and disconnect request review. The lab records a handoff locally. No operator receives a message. A process crash can prevent cleanup. Stop requests are interpreted by simple word rules, which can misread negations. No language model decides intent. No raw speech or transcript is persisted by the lab.

For an opt-in human check, allow microphone access only when prompted by your own click, use the fictional phrases above and inspect the final terminal result. Capture lasts six seconds. The worker accepts at most six turns, eight seconds of mono 16 kHz float audio per turn, 45 seconds idle and 15 seconds waiting on recognition. Timing out cannot cancel an already running CPU thread. This is turn-based playback interruption, with no continuous listening, acoustic echo cancellation guarantee or simultaneous speech test.

**Pending** — human microphone, accents and noise, long pauses, hosted LiveKit dispatch and shutdown, speech provider latency and cost. A generated clip run cannot establish any of those. The provider worker checks the dispatch room and backend context and attempts finalization on shutdown. A lost shutdown acknowledgement still needs operator review. No provider run is required for the text simulator.

## Dashboard proof

The PR's CI run uploads a **fictional-dashboard** artifact with Chromium screenshots and silent recordings. It captures the previous screen when the base still has a Call button. It exercises the text scenario, correction and session and phone tabs against a disposable backend and fails on a POST during preview. Run `python e2e/dashboard.py after proof` with Playwright 1.59.0, Chromium, the fictional API on 127.0.0.1:8000 and the built frontend on 127.0.0.1:3000 using matching demo tokens. The test records the screen. Use a clean local demo only. It never requests a microphone or calls the speech worker.
