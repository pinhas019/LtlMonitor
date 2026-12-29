# Following a host's skills

With a `skills` section in the host config the monitor stops being "one spec, one skill". It
finds whatever skills the host offers, gets each one a spec, and judges whichever is running
by that skill's own spec. No skill is named in this repo. Without the section nothing changes.

UML: [uml/skills.md](uml/skills.md). Wire: `/monitor/skills` in [api.md](api.md).

## What happens

1. **Discover.** The host latches a catalogue. A skill added to it, or removed from it, is
   picked up while the monitor runs.
2. **Observe.** Next to the robot's sensors, a spec may use the run itself (`skill_running`,
   `skill_ended`, `skill_success`, `skill_cause`, `skill_paused`, `skill_hung`) and every scalar in that skill's own status, as `<skill>__<field>`. These
   are the skill's **own account of itself**, not a measurement, and the schema says so.
3. **Get a spec**, when the skill appears and not when it starts, because writing one takes
   seconds to minutes. The first source in the config that knows the skill answers. A
   hand-written spec that is refused is reported, never quietly replaced by a generated one.
4. **Judge.** A run starts: its spec is loaded. It ends: the monitor stays on for `settle_s`,
   then pauses. A run whose skill has no usable spec is **not judged** (`run.monitored: false`),
   never judged by another skill's spec. In a recipe the next step starts the moment one ends;
   the ended one is held for `handover_s`, so every step gets its own result.

## The config

```yaml
skills:
  source:                          # where the host announces its skills
    kind: orchestrator
    catalogue: /skills/catalogue   # latched JSON {"skills": [{name, description, params, ...}]}
    state: /orch/state             # latched JSON: running step, outcome, every skill's status
    handover_s: 2                  # at least one tick, better two
  specs:                           # tried in this order
    - {kind: files}                # formulas_<skill>.json in the config volume or the package
    - kind: guided                 # for a local model; `generated` for a large one, see below
      cache_dir: /data/specs       # accepted specs are kept here and reused
      attempts: 3                  # how often the model is asked
      llm:
        kind: openai_chat          # the OpenAI chat-completions protocol, which llama.cpp speaks
        url: http://127.0.0.1:<port>/v1
        model: Qwen3.5-4B-Q4_K_M   # a label for llama.cpp; part of a kept spec's identity
        timeout_s: 120
        options:                   # merged into the request body
          temperature: 0.3
          max_tokens: 1500
          chat_template_kwargs: {enable_thinking: false}
  settle_s: 3
  retry_s: 300                     # ask again after the model could not be reached
  hung_after_s: 60                 # a running skill whose status stands still this long has hung
```

A service that needs a key takes `api_key_file: <path>` or `api_key_env: <NAME>` under `llm`. The
key itself is never in the config, a log or a report, and is refused over plain http. What is sent to the model: the skill's description, parameters and objects, and the names,
docs and recently seen text values of the fields. No images and no sensor streams.

Another host, spec source or model protocol is one registered class (`SKILL_SOURCES`,
`SPEC_SOURCES`, `LLM_CLIENTS`) and its `kind` in the config.

## The local model: llama.cpp

Any `llama-server` works; no key, no internet. Specs are written when a skill appears and then
kept, so the server is idle afterwards and may be stopped.

```bash
docker run -d --rm --name <name> --gpus all --read-only --tmpfs /tmp -v <models dir>:/models:ro \
  -p 127.0.0.1:<port>:8080 ghcr.io/ggml-org/llama.cpp:server-cuda \
  -m /models/<model>.gguf --host 0.0.0.0 --port 8080 -ngl 99 -c 4096 --parallel 1
```

**`guided` or `generated`.** With `generated` the model writes the whole spec. A 4B model cannot:
it slips on the notation and repairs a spec by repeating it. With `guided` it only picks up to six
faults, each "field, comparison, value", and `describer/guided_spec.py` writes the rules, the
formulas and what every skill shares (running, ended, succeeded, hung). The server holds the
answer to a JSON schema made from this robot's own fields, so an unknown field cannot come out.

Measured with Qwen3.5-4B Q4_K_M on an RTX 3070 Ti (2026-12-29), over three skills:

| source | specs that passed | time per skill |
|---|---|---|
| `generated` | 1 of 6 | 30-40 s |
| `guided` | 18 of 18 | about 5 s |

The `generated` runs reused one random seed for every repair, so varying it may help a little.
All 18 watch for a fall. None of their 17 distinct rules fires on the 118 recorded readings of
the real G1 in `data/`, which show a healthy robot that hardly moves.

**Sharing a server** whose LoRA adapter serves another program: switch the adapter off for these
requests with `options: {lora: [{id: 0, scale: 0.0}]}`. A 4096 context is enough for the navigation
profile (prompt about 2000 tokens). With one slot the other program waits about 5 s per new skill.

## What a generated spec must pass

`core/spec_gate.py`, applied to a fresh answer and to a kept file alike. Every refusal goes
back to the model as a repair instruction.

- the usual contract: known fields, declared propositions, known fault categories
- expressions are comparisons over names and constants: no calls, attributes or subscripts
  (the monitor enforces this one itself on every pushed spec)
- a text value compared with a status field is one that field has reported
- a healthy robot breaks nothing at the start or at a successful end, tried with the schema's
  defaults and with every other value it lists under `normal`; a failed run is not a success,
  nor the reverse. This is what catches an inverted rule like `G(!upright)`
- every formula compiles in Spot

Step limits a model invents are dropped, and it is told to set no time limits: nothing tells
it how long the skill takes. A hang is `skill_hung`, whose limit is this robot's config.

A hand-written spec skips the seen-value and healthy-robot checks: its author may know better.

`guided` puts each fault through this gate by itself, leaves a refused one out (and logs it), and
asks the model again only when none is left.

## Limits

- A `guided` spec takes success and failure from the skill's own word. It adds sensor faults, but
  no sensor proof of success, such as "the goal is near". Write that by hand (next point).
- A small model still picks some faults that do not fit. It sometimes gives a skill that stands still
  a navigation fault, which fires if the planner still reports an earlier blocked trip, or
  gives a pick an obstacle distance the object itself may break.
- The gate shows that a spec is sound on a healthy run. It cannot show that the spec looks
  for the *right* faults. Review one before relying on it: copy it from `cache_dir` to
  `formulas_<skill>.json`, correct it, and the `files` source uses that instead.
- A run shorter than about two ticks may end before the monitor has a verdict.
- After a step or goal ends, the next one is judged only from `handover_s` on; one shorter than
  that is not judged at all.
- `skill_hung` needs a status that changes while the skill works. A long skill with a constant
  status is a false alarm: raise `hung_after_s`.
- `normal` is filled in for this repo's pose and navigation schemas. A new sensor without it is
  checked against its default only.
- A new status field seen for the first time asks for a new spec, after the run.
