# Deployment: containers, mounts, devices

UML deployment diagram. All containers use host networking on one pc, share the sim's IPC
namespace (Fast DDS shared memory), and talk only on 127.0.0.1.

```mermaid
flowchart TB
  subgraph HOST["«device» the pc: Linux, docker, NVIDIA GPU, X11"]
    subgraph D1["«execution env» sim (skill-monitor/g1-sim)"]
      A1["ros2_control_node + MuJoCo<br/>viewer on X (view overlay)"]
    end
    subgraph D2["«execution env» policy (g1-policy)"]
      A2["policy_node.py"]
    end
    subgraph D3["«execution env» g1 (g1-agent)"]
      A3["sim_agent.py + the rows it starts"]
    end
    subgraph D4["«execution env» console (g1-pc-gpu, CUDA torch)"]
      A4["g1_console.py + every pc row"]
    end
    subgraph D5["«execution env» panel (g1-sim)"]
      A5["viewer_panel.py"]
    end
    subgraph D6["«execution env» live (g1-sim), setup only"]
      A6["fetch_live.sh"]
    end
    subgraph FS["«artifact» files"]
      F1["var/live/{robot,pc,config,interfaces}<br/>mounted :ro"]
      F2["var/g1console/robot → /data/robot"]
      F3["var/g1console/pc → /workspaces/TRAV/local"]
    end
    GPU[("«device» GPU")]
    X[("«device» X display")]
  end
  GH[("«node» github.com<br/>CBG-HUMANOID")]

  A6 -->|"git, GH_TOKEN"| GH
  A6 -->|writes| F1
  A3 -->|reads| F1
  A3 -->|"seeds, writes"| F2
  A3 -->|"seeds"| F3
  A4 -->|reads| F1
  A4 -->|"reads, writes"| F3
  A1 --- GPU
  A4 --- GPU
  A1 --- X
  A4 --- X
  A5 --- X
```
