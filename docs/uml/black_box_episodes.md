# Black-box episode monitoring: UML

The prose is in [../black_box_episodes.md](../black_box_episodes.md). These diagrams show
the path that was run and measured: recorded episodes evaluated in one process, then
browsed in the viewer. The live ROS path (`play` → evaluator → monitor → console) is
drawn in [../architecture.md](../architecture.md) and has not been run for this skill.

## Class diagram: what is built from which input

The three inputs are the skill description, the sensor scheme and the topic data. Each
artifact a human derives from them is a class here; a dependency arrow means "reads".

```mermaid
classDiagram
  direction LR
  class SkillDescription {
    <<input, text>>
    g1_bottle_grab.md
  }
  class SensorScheme {
    <<input, JSON>>
    g1_sim_sensors.json
    topics, types, rates, fields
  }
  class Episode {
    <<input, topic data>>
    steps.jsonl : state 50 Hz
    frames/*.jpg + frames.jsonl : camera
  }
  class AdapterSpec {
    <<artifact, per robot>>
    g1_pick_place_sim.json
    +reset()
    +keys() frozenset
  }
  class Spec {
    <<artifact, per skill>>
    formulas_g1_bottle_grab.json
    atomic_propositions
    ltl_formulas
    named_failure_modes
    terminal_success
  }
  class SensorState {
    +update(source_id, msg)
    +tick(t) dict
  }
  class Freshness {
    +stamp(source_id)
    +stale_sources() list
  }
  class MultiMonitor {
    <<spot>>
    +step(aps) dict~name, status~
  }
  class episodes {
    <<module sim/episodes.py>>
    +events(ep_dir) list
    +run(evts, spec, monitor, trace) dict
    +evaluate(root, out_csv, trace_dir) list
  }
  class PhaseMachine {
    <<core/phase_machine.py>>
    +step(phases, aps) (phase, fault)
    +reset()
  }
  class viewer {
    <<module sim/viewer.py>>
    GET /api/episodes
    GET /api/monitor
    GET /api/trace
    GET /frame
  }
  SensorScheme <.. AdapterSpec : written from
  SkillDescription <.. Spec : written from
  AdapterSpec <.. Spec : uses keys of
  SensorState o-- AdapterSpec
  episodes ..> Episode : reads
  episodes ..> SensorState : folds messages
  episodes ..> Freshness : source clocks
  episodes ..> MultiMonitor : steps
  episodes ..> PhaseMachine : steps (same as monitor_node)
  episodes ..> Spec : evaluates APs
  viewer ..> episodes : reads results.csv, traces, monitor.json
```

## Sequence diagram: one tick of `run()`

The monitor ticks at the adapter's `tick_hz` (10 Hz) on the episode's sim clock up to
the 25 s horizon, whether or not messages are still arriving.

```mermaid
sequenceDiagram
  participant R as run()
  participant S as SensorState
  participant F as Freshness
  participant P as ap_values()
  participant M as MultiMonitor (Spot)
  loop every 0.1 s of sim time, t = 0 .. 25
    loop each message with stamp ≤ t
      R->>S: update(source_id, payload)
      R->>F: stamp(source_id)
    end
    R->>S: tick(t)
    S-->>R: sensor values (windowed, aggregated)
    R->>F: stale_sources()
    F-->>R: <source>_fresh (AdapterSpec.freshness_keys)
    R->>P: rules of the spec over the sensor values
    P-->>R: AP booleans
    R->>M: step(APs)
    M-->>R: status and automaton state per formula
    R->>R: PhaseMachine.step(APs) -> phase, phase fault
    opt trace requested
      R->>R: append {t, phase, verdict, sensor, aps, status, automata, topics}
    end
  end
  R->>R: verdict = earliest failure mode or phase fault, else horizon_success, else not_held_at_end
```

## Deployment diagram: where each piece runs

```mermaid
flowchart LR
  subgraph IMG["«execution environment»"]
    EVAL["«component» episodes eval<br/>real Spot automata, in one process"]
  end
  subgraph HOST["«device» dev host"]
    DS[("«artifact» dataset dir<br/>steps.jsonl, frames/")]
    OUT[("«artifact» results.csv<br/>traces/*.json")]
    VIEW["«component» viewer :8092"]
    BR["«component» browser"]
  end
  DS -- "mounted :ro" --> EVAL
  NOTE["execution environment: docker image skill-monitor/monitor:dev, ROS humble + Spot<br/>host: python3 ≥ 3.10, stdlib only"]
  style NOTE fill:none,stroke-dasharray:3 3
  EVAL -- "writes" --> OUT
  OUT --> VIEW
  DS -- "JPEGs" --> VIEW
  VIEW -- "HTTP, 127.0.0.1 only" --> BR
```
