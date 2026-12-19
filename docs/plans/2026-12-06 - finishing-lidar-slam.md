# Finishing lidar, maps and navigation (2026-12-06)

Work stopped on 2026-11-01 with nearly everything built on `ros2-nav2` and
the last two days of it never checked on the floor. This plan is the
shortest route from there to "done and on `main`".

Follows [2026-10-26 - localization-plan.md](2026-10-26%20-%20localization-plan.md)
and [2026-10-25 - lidar-safety-and-nav2.md](2026-10-25%20-%20lidar-safety-and-nav2.md).
Those stay the reference for how things work; this one only lists what is
left.

Written from the plan documents and the commit history. The robot was
switched off on 2026-12-06, so nothing here was checked against it.

## What "finished" means

All of these, seen on the floor by Arlen:

1. Cold boot, no gamepad: Bloop finds itself on the right floor's map
   without moving.
2. "Hey Bloop, go to the kitchen" from idle: the lidar starts, it drives
   there around furniture, the lidar stops.
3. Dragged or carried mid-trip: it stops, finds itself, carries on.
4. Saying "stop" stops a trip within about a second.
5. Carried upstairs: the map switches and a trip there runs.
6. Driven at a box or a barrier line with the gamepad: it refuses.
7. The map learner is either switched on for good or removed. Not half of
   each.
8. The branch is merged to `main` and the old plans are in `done/`.

## Where it stands

| Piece | Built | Checked on the floor |
| --- | --- | --- |
| Lidar driver, mapping, saved maps | yes | yes (October) |
| Lidar in the safety rules | yes | yes, rear only (the front ToFs trip first) |
| Barriers, Nav2 and gamepad | yes | yes; gamepad stops closer than 20 cm |
| The judge (phase 1) | yes | yes, 2026-10-30 |
| The search (phase 2) | yes | on recordings; no floor results written down |
| Self-check, pick-up and push (2b) | yes | readings recorded; exit not written down |
| Held trips, voice stop, off map (phase 3) | yes | no |
| New planner and controller (Smac Lattice, MPPI) | yes | one evening; the Pi's load not measured |
| Second floor | code yes | no; only `groundfloor` was saved at last record |
| Learner watching (4a, 4b) | yes | the watch week never ran |
| Learner updating maps (4c) | yes, switched off | no; the wrong-pose check fails |
| Lidar on at the wake word | no | |

## Steps

Each step says who does it. "Claude" means with the robot powered and on
the network, wall switch off unless stated. "Floor" means Arlen, gamepad in
hand.

### 1. Wake it up (Claude, one evening)

Five weeks is long enough for things to drift.

- Power on. Every unit starts, nothing failed, journals clean.
- Confirm the robot runs `1014cfe`, and note what it holds: maps, places,
  barriers, recordings, the learner's tally, `localization.json`.
- Run the test suite on the Mac and the redeploy on the robot.
- Tag today's commit `nav-known-good` so there is a fixed point to go back
  to.
- Replay every recording through the judge and the search and confirm the
  October tables still come out the same.

**Exit:** a short note in this file: what is deployed, what data is on the
robot, anything that changed.

### 2. Catch-up floor session (Floor, one evening; Claude watches the journals)

Everything built in the last two days and never checked, in one pass. Claude
writes the numbered checklist before the session; the items are the exits
already written in the localization plan:

- **Phase 2:** carried to a dozen spots and set down, right place within
  about 5 s, never a wrong room. Slipped a metre along the hallway, turned
  half round by hand. Ten minutes of gamepad driving without a drop.
- **Phase 2b:** picked up and put back; picked up and carried; pushed.
- **Phase 3:** a trip from idle; dragged mid-trip; "stop" during a trip and
  during a hold; on the counter; a place asked for while it is still
  working out where it is.
- **Planner and controller:** a trip out of a tight spot, a trip through a
  doorway, a chair put in the way. `top` on the Pi during each.
- **The October exit:** cold boot with no gamepad; driven at a box.

**Exit:** each check marked pass or fail in this file, with the journal
times for the failures.

### 3. Fix what step 2 found (Claude, then a short floor re-test)

One fix per commit. The "fixes to try" table in the localization plan is
the menu: a fix from it is built only when step 2 showed its symptom. If
the Pi cannot keep up with MPPI, trim it first (fewer tries, shorter
horizon) before considering going back.

**Exit:** every step 2 check passes.

### 4. The second floor (Floor, one evening)

Several floors was a requirement from the start and has the least evidence.

- Map upstairs, save it, add a place and a barrier at the stair head.
- Carried upstairs: the map switches by itself. A trip runs there.
- Carried back down: it switches back.
- Booted upstairs with `groundfloor` as the last used map.

**Exit:** all four pass. Recordings taken during the session go in with the
others so the replay covers both floors.

### 5. Three small gaps (Claude, one or two evenings, then a floor check)

- **Lidar on at the wake word.** Arlen's decision from October, never
  built. Today the first trip after an idle waits in silence for the lidar.
- **The gamepad stops too close to a barrier.** The stop distance grows
  with speed, or the stop moves out a little. Measure first.
- **Nav2 drives alone for about 4 s if the nav bridge dies mid-trip.** The
  motion service drops Nav2's commands when the bridge has gone quiet.

Left as they are, on purpose: a robot standing inside a barrier band is
driven out by gamepad; Bloop does not announce arrival unprompted (that
belongs with the voice work).

**Exit:** each seen once on the floor.

### 6. The learner: finish it or remove it (decision, then Claude)

The watching half costs nothing and can run through steps 2 to 5, which
gives the watch week for free.

The updating half has one open check, and it is a real one: learning from a
position that is slightly but steadily wrong punches holes in the map and
then accepts a wrong position.

**Recommendation: two evenings, then decide on the result.**

- Evening 1, on recordings only. Learn only from the best-confirmed poses:
  tighten each pose on the fine grid before it teaches anything, and skip a
  visit that would change too many squares at once. Both are already rows
  in the fixes-to-try table.
- Evening 2. Re-run the wrong-pose check and look at what the watch week
  drew.
- **If the check passes** and the watch week shows only real changes: tick
  "Learner updates maps", run the 4c floor exit (coffee table, door, floor
  switch, "forget").
- **If it does not:** remove the updating half (the second map server, the
  planning map, the override file and the switch). Keep the watching half
  only if its drawing was useful during the week; otherwise remove that
  too. Saved maps, re-mapped by hand when the house changes a lot, are a
  finished feature.

**Exit:** `learner_updates_maps` is either on by default or gone.

### 7. Close out (Claude)

- `docs/ARCHITECTURE.md` matches what runs.
- Read `setup.sh` against what the robot has installed, so a fresh card
  would get the same. (A real fresh-card install is the only true test and
  needs a spare card; Arlen's call whether to do it.)
- Results from steps 1 to 6 folded into this file; the October plans moved
  to `docs/plans/done/`.
- Merge `ros2-nav2` into `main`.

## What it needs from Arlen

- Three or four evenings on the floor: steps 2, 4, a short re-test after 3
  and 5, and the learner's floor exit if it survives.
- One decision: the learner, after its two evenings.
- The robot left powered and on the network between sessions, wall switch
  off, so Claude can deploy and read journals.

Rough size, as a guess: eight to ten evenings in all, about half of them
Claude working alone.

## Not in this plan

- The technical debt review. Finish this first: splitting `nav_node.py` is
  much safer once the learner question is settled and there is a floor
  checklist that passes.
- The voice going deaf while a tool waits (UX audit, cluster A). The trip
  tool's own stop is covered in step 2; the wider fix is voice work.
- A simulator. Nav2's loopback simulator would let Claude run trips without
  the floor and is worth setting up for the debt work, but it cannot stand
  in for any check above.
