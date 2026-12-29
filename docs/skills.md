# Following a host's skills

With a `skills` section in the host config the monitor stops being "one spec, one skill". It
finds whatever skills the host offers, gets each one a spec, and judges whichever is running
by that skill's own spec. No skill is named in this repo. Without the section nothing changes.

UML: [uml/skills.md](uml/skills.md). Wire: `/monitor/skills` in [api.md](api.md).

## What happens

1. **Discover.** The host latches a catalogue. A skill added to it, or removed from it, is
   picked up while the monitor runs.
2. **Observe.** Next to the robot's sensors, a spec may use the run itself (`skill_running`,
   `skill_ended`, `skill_success`, `skill_cause`, `skill_elapsed_s`, `skill_unchanged_s`,
   `skill_paused`) and every scalar in that skill's own status, as `<skill>__<field>`. These
   are the skill's **own account of itself**, not a measurement, and the schema says so.
3. **Get a spec**, when the skill appears and not when it starts, because writing one takes
   seconds to minutes. Sources are tried in the config's order.
4. **Judge.** A run starts: its spec is loaded. It ends: the monitor stays on for `settle_s`,
   then pauses. A run whose skill has no usable spec is **not judged** (`run.monitored: false`),
   never judged by another skill's spec.

## The config

```yaml
skills:
  source:                          # where the host announces its skills
    kind: orchestrator
    catalogue: /skills/catalogue   # latched JSON {"skills": [{name, description, params, ...}]}
    state: /orch/state             # latched JSON: running step, outcome, every skill's status
  specs:                           # tried in this order
    - {kind: files}                # formulas_<skill>.json in the config volume or the package
    - kind: generated
      cache_dir: /data/specs       # accepted specs are kept here and reused
      attempts: 3                  # the first answer plus repairs
      llm:
        kind: openai_chat          # any service with the OpenAI chat-completions protocol
        url: https://<provider>/v1
        model: <model>
        api_key_file: /data/llm_api_key     # or api_key_env: NAME
        timeout_s: 60
        options: {}                # merged into the request body
  settle_s: 3
  retry_s: 300                     # ask again after the model could not be reached
```

The key itself is never in the config, a log or a report, and is refused over plain http.
What is sent to the model: the skill's description, parameters and objects, and the names,
docs and recently seen text values of the fields. No images and no sensor streams.

Another host, spec source or model protocol is one registered class (`SKILL_SOURCES`,
`SPEC_SOURCES`, `LLM_CLIENTS`) and its `kind` in the config.

## What a generated spec must pass

`core/spec_gate.py`, applied to a fresh answer and to a kept file alike. Every refusal goes
back to the model as a repair instruction.

- the usual contract: known fields, declared propositions, known fault categories
- expressions are comparisons over names and constants: no calls, attributes or subscripts
  (the monitor enforces this one itself on every pushed spec)
- a text value compared with a status field is one that field has reported
- a healthy robot breaks nothing at the start or at a successful end; a failed run is not a
  success, nor the reverse. This is what catches an inverted rule like `G(!upright)`
- every formula compiles in Spot

Step limits a model invents are dropped: nothing tells it how long the skill takes.

## Limits

- The gate shows that a spec is sound on a healthy run. It cannot show that the spec looks
  for the *right* faults. Review one before relying on it: copy it from `cache_dir` to
  `formulas_<skill>.json`, correct it, and the `files` source uses that instead.
- A run shorter than about two ticks may end before the monitor has a verdict.
- In a recipe the next skill starts at once, so the finished step's last tick is not judged.
- A new status field seen for the first time asks for a new spec, after the run.
