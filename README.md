# grok-log-triage

Point it at a Unity / mod-loader log; it extracts every distinct failure and asks
**Grok** to diagnose each one, grounded in the stack frames.

I built this for a mod I maintain: a few thousand log lines per session, the same
crash repeated a dozen times, and the actual cause buried under three frames of
engine noise. Reading that by hand is slow and error-prone, and it is exactly the
kind of bounded task a model is good at — *if* you hand it the right 40 lines
instead of the whole file.

That mod is **[probably-hired](https://github.com/derry2910/probably-hired)** — a
labour-dispatch framework for the Unity game 《深空当铺 / Probably Stolen》.

```
$ grok-log-triage Player.log --context DEV_NOTES.md -o report.md
4 incident(s) parsed; asking grok-4.7...
wrote report.md
```

## What it actually does

1. **Parse** — finds exception blocks, their stack frames, and a few lines of
   leading context. Anything that cannot be traced back to a concrete frame is
   ignored rather than guessed at.
2. **Deduplicate** — the same crash logged six times is one incident with six
   occurrence line numbers. Fingerprints are built from the exception type, the
   message, and the first three frames.
3. **Diagnose** — one request for the whole report, with the incidents as JSON.
   The response is constrained to a fixed schema, so the output is renderable
   instead of prose you have to re-read.
4. **Render** — a markdown report: summary table, collapsible log excerpt, and
   per-incident root cause, confidence, and fix steps.

If the model call fails — no key, network down, refusal — the report still gets
written, with domain heuristics in place of the diagnosis and a note saying so.
A triage tool that dies because one call died is not a triage tool.

## Quick start

```bash
git clone <this repo> && cd grok-log-triage
export XAI_API_KEY=...            # https://console.x.ai

python -m grok_log_triage Player.log -o report.md
```

No key, no problem — the extraction half is fully offline:

```bash
python -m grok_log_triage examples/sample-player.log --offline -o report.md
```

`examples/sample-report.md` is the committed output of exactly that command.

`examples/grok-report.md` is the same log diagnosed for real: one call to `grok-4.7`,
1,706 prompt + 2,109 completion tokens, 44.5 s, four incidents — each with a category,
a root cause, a confidence, and the log lines that support it.

`examples/grok-report-with-context.md` is the same run with the mod's own
`DEV_NOTES.md` handed over via `--context`. It costs more (4,211 + 6,424 tokens,
113 s) and it is visibly more specific. The interesting part is `i4`: without the
notes the model reports high confidence and asserts the service instance is null;
with the notes it drops to `low` and says outright that the frames do not contain
the null. Grounding made it *less* sure, which is the behaviour the prompt asks for.

## Pointing it at another endpoint

The client only assumes "an HTTP endpoint that speaks OpenAI-style chat completions",
so it works against a gateway, a self-hosted proxy, or anything else that vendors
the same shape. `--base-url` accepts three forms:

| You give | It calls |
|---|---|
| `https://api.x.ai` | `https://api.x.ai/v1/chat/completions` |
| `https://gateway.example/v1` | `https://gateway.example/v1/chat/completions` |
| `https://gateway.example/api/chat/completions` | exactly that |

Start with a probe, which costs no tokens and tells you the model ids:

```bash
export XAI_API_KEY=...
python -m grok_log_triage --probe --base-url https://gateway.example/v1
```

Then run against whichever id came back:

```bash
python -m grok_log_triage Player.log \
  --base-url https://gateway.example/v1 --model grok-4.7 \
  -o report.md
```

Three things differ between gateways, all handled:

- **The `/v1` segment.** Both `https://gateway.example` and
  `https://gateway.example/v1` work; a URL that already ends in `/chat/completions`
  is used verbatim, for gateways with a path the client cannot guess.
- **`response_format`.** Some gateways reject it with a 400. The client detects
  that, drops the field, and asks for JSON in the prompt instead —
  `parse_json_payload` already tolerates fences and chatter around the object.
- **Auth headers.** Anything that is not `Authorization: Bearer` goes through
  `--header`, repeatable, and it overrides the default when the names collide:

```bash
python -m grok_log_triage Player.log \
  --base-url https://gateway.example/v1 \
  --header "x-api-key: sk-live-..." \
  --header "X-Channel: 7"
```

Note that a third-party gateway sees every prompt you send it. The bundled sample
log is synthetic on purpose — do not point this at a real `Player.log` on an
endpoint you do not trust.


## Options

| Flag | Meaning |
|---|---|
| `-o, --out` | where to write the markdown report (default: stdout) |
| `--json` | also dump the parsed structure + diagnoses as JSON |
| `--context FILE` | project notes passed to the model as grounding (e.g. your `DEV_NOTES.md`) |
| `--model` | model id, default `grok-4.7` |
| `--base-url` | OpenAI-compatible endpoint, default `https://api.x.ai` |
| `--header NAME:VALUE` | extra request header, repeatable |
| `--probe` | list the models the endpoint exposes, then exit |
| `--max-incidents N` | cap what goes into the prompt, default 8 |
| `--offline` | never call the API |
| `--api-key` | takes precedence over `XAI_API_KEY` |

Exit codes: `0` report written, `2` no failures found in the log.

## Why these design choices

**Standard library only.** `urllib`, `json`, `argparse`, nothing else. The tool
runs on any Python 3.10+ without a virtualenv, which matters when the thing you
are debugging is a game launcher on a Windows box.

**One request, not N.** Incidents are batched into a single call so the model can
notice that three "different" crashes share a first frame. It also keeps cost
predictable: about 1–2k prompt tokens for eight incidents.

**JSON out, not prose.** The system prompt fixes the response shape
(`id` / `category` / `root_cause` / `confidence` / `fix` / `evidence`), and the
parser tolerates fenced blocks or chatter around the object. Confidence is a
first-class field because a wrong guess presented confidently is worse than no
answer.

**Evidence must be a substring of the log.** The prompt forbids inventing file
paths or method names, and asks for the literal line that supports each claim.
It does not make the model honest, but it makes dishonesty visible.

**Heuristics as a fallback, not a substitute.** `report.py` carries a small table
of what a domain-aware human checks first for Harmony failures, scanner rejections
and lifecycle misuse. Those are written as "here is how to confirm", not as
diagnoses.

## Tests

```bash
python -m unittest discover -s tests -v
```

22 tests, no network. The client is exercised against a local stub server that
asserts the request path, auth header, model, and `response_format`; the parser is
exercised against `examples/sample-player.log`, which is synthetic.

## Limits

- Tuned for Unity `Player.log` and BepInEx-style loaders. Other formats will parse
  but may segment badly.
- It does not read the binary, the save file, or your source — only the log and
  whatever `--context` you give it.
- Model output is a hypothesis. The report says so on every page for a reason.

**Privacy**: logs contain install paths, player IDs, and sometimes save data.
Read the report before you paste it anywhere; the tool does not redact.

## License

MIT.

---

## 中文说明

把 Unity / Mod 加载器的日志丢进去，自动抽出所有**去重后的故障**，交给 Grok 诊断。

- **解析**：定位异常块、调用栈和前几行上下文；对不上具体栈帧的内容一律不猜
- **去重**：同一个崩溃刷了六次 = 一条故障 + 六个行号（指纹取「异常类型 + 消息 + 前三帧」）
- **诊断**：所有故障打包成**一次**请求，返回结构化 JSON（根因 / 置信度 / 修复步骤 / 证据行）
- **兜底**：没 key、断网、被拒，报告照出，换成启发式规则并明确标注

```bash
export XAI_API_KEY=...
python -m grok_log_triage Player.log --context DEV_NOTES.md -o report.md
python -m grok_log_triage examples/sample-player.log --offline   # 不需要 key
```

纯标准库实现（`urllib` / `json` / `argparse`），Python 3.10+，不装任何依赖。
22 个测试全部离线运行，客户端测到本地 stub server 的请求头与参数。

注意：日志里可能含安装路径、玩家 ID 和存档数据，工具不做脱敏，贴出去之前自己看一眼。
