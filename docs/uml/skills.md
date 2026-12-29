# Following a host's skills: UML

The prose is in [../skills.md](../skills.md).

## Class diagram

```mermaid
classDiagram
  direction LR
  class Registry {
    +register(kind)
    +problems(cfg) list
    +create(cfg, injected) object
  }
  class SkillSource {
    <<abstract>>
    +heartbeat str
    +run SkillRun
    +topics() dict
    +on_message(slot, doc)
    +skills() dict
    +status(skill) dict
  }
  class SkillDescriptor {
    <<frozen>>
    +name str
    +brief() str
  }
  class SkillRun {
    <<frozen>>
    +skill str
    +seq int
    +running bool
    +success bool
  }
  class SkillSignals {
    +update() bool
    +schema() dict
    +values() dict
  }
  class SensorAdapter {
    <<abstract>>
  }
  class SkillDirector {
    +on_adapter(schema, tick_hz)
    +on_spec(skill, key, result)
    +on_spec_status(ok, skill, problems)
    +on_monitor_status(state, started)
    +refresh()
  }
  class SpecSource {
    <<abstract>>
    +find(request) SpecResult
  }
  class guided_spec {
    <<module>>
    +answer_schema(schema) dict
    +build(skill, description, faults) dict
    +write(skill, brief, schema, ask, check, attempts) tuple
  }
  class LlmClient {
    <<abstract>>
    +model str
    +complete_json(prompt, schema) dict
  }
  class spec_gate {
    <<module>>
    +problems(spec, schema, compile) list
    +unsafe_expressions(spec) list
  }
  SkillSource <|-- OrchestratorSource
  SkillSource o-- SkillDescriptor
  SkillSource o-- SkillRun
  SkillSignals --> SkillSource
  SensorAdapter <|-- SkillAwareAdapter
  SkillAwareAdapter o-- SensorAdapter : robot
  SkillAwareAdapter *-- SkillSignals
  SkillsNode *-- SkillDirector
  SkillsNode *-- SpecChain
  SkillDirector --> SkillSource
  SpecChain o-- SpecSource
  SpecSource <|-- FileSpecs
  SpecSource <|-- GeneratedSpecs
  GeneratedSpecs <|-- GuidedSpecs
  GuidedSpecs ..> guided_spec
  GeneratedSpecs o-- LlmClient
  LlmClient <|-- OpenAiChatClient
  FileSpecs ..> spec_gate
  GeneratedSpecs ..> spec_gate
  Registry ..> SkillSource : creates
  Registry ..> SpecSource : creates
  Registry ..> LlmClient : creates
```

## Sequence: a skill appears, runs and ends

```mermaid
sequenceDiagram
  participant H as Host orchestrator
  participant E as Evaluator
  participant S as Skills node
  participant L as Model
  participant M as Monitor
  H->>S: catalogue (latched)
  H->>E: catalogue, state
  E->>S: /monitor/adapter (sensors and skill fields)
  S->>L: prompt
  L-->>S: spec
  S->>S: spec_gate
  opt refused
    S->>L: the problems, please repair
    L-->>S: spec
  end
  Note over S,L: guided: the model picks faults<br/>within a JSON schema, the node writes the spec
  S->>S: keep it in cache_dir
  H->>S: state: skill runs
  S->>M: /monitor/load_spec
  M-->>S: /monitor/spec_status
  loop every tick
    H->>E: sensors, skill status
    E->>M: /monitor/observation
    M->>M: verdict
  end
  H->>S: state: ended
  S->>M: pause, after settle_s
```

## State: one skill's spec

`changed` = the skill's description or its status fields. A ready skill is asked for again only
when it is not running, and keeps its spec meanwhile.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> generating : announced
  generating --> ready : passed the gate
  generating --> failed : no usable spec
  ready --> generating : changed
  failed --> generating : changed, or retry_s after no connection
  ready --> failed : refused by the monitor
  ready --> [*] : left the catalogue
  failed --> [*] : left the catalogue
```
