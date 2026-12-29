# Skill: G1 bottle grab

Written the way the skill's owner would describe it. Source: the dataset README; no
system code.

The G1 humanoid stands at a table with one bottle on it. Driven by a VLA policy
(GR00T) through a whole-body controller (SONIC), with a residual RL policy on the
arm, it reaches for the bottle, closes its hand around it, and lifts it.

- **Grasp:** the hand touches the bottle with at least two contact groups (thumb
  and finger, or palm and two fingers), each pressing harder than 0.3 N.
- **Lift:** the bottle rises at least 10 cm above where it started.
- **Hold:** it is still grasped and still at least 10 cm up at the end of the
  episode. An episode runs 25 s, and the stack publishes state the whole time.
- **Never:** knock the bottle over, push it off its spot along the table, or
  let it go while it is in the air. The robot itself must stay upright, and the
  policy's actions and the camera must stay current.

Success is a bottle held up at the end. Anything listed under "never", the stack
going quiet before 25 s, or reaching 25 s without holding the bottle up, is a
failure.
