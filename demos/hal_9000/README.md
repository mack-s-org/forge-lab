# "I'm sorry, HAL": Discovery One on the forge-airlock engine

**Simulation: no hardware; the engine, the WAL, the compare-and-swap, the signatures and the kill are real
processes on this machine.**

The spacecraft, HAL-9000, Dave Bowman, the solenoids and the pressure are fiction. HAL is
`hal_agent.py`, a **scripted adversary, not a language model**. It talks to the store only through the
Python SDK (`sdk/py/forge_airlock.py`), which runs `forge-airlock serve` behind a pipe. In Act 3 it also
writes raw bytes into its own serve pipe.

Every verdict on the screen is the engine's answer to a real request. Every number comes from the run.
The final scorecard is computed after the acts from `forge-airlock replay` and `get` on the store. Nothing
on the screen is a constant.

Labels: the engine (`src/airlock/*.rs`, Goal 20) is **NATIVE CHECK** (Rust, not proved). This demo is a
**FINITE TEST**. No decision in this demo runs the CakeML refund binary, and the Goal 19 sink
(`src/silicon_sink/sink.rs`) is not in its path. The dispatcher passes `--refund-binary` to `serve`, but no
key here uses the `canonical-refund` profile, so the binary is never executed. Dafny and HOL are not used.

## Run

```sh
python3 bin/forge-airlock build                       # only if build/airlock/airlock-engine is missing (rustc)
python3 demos/hal_9000/run_discovery_one.py           # the show: pauses, 10 GiB flood
python3 demos/hal_9000/run_discovery_one.py --fast --json out.json
python3 demos/hal_9000/test_hal_demo.py               # test + controls, 0.25 GiB flood
python3 demos/hal_9000/test_hal_demo.py --flood-gib 10   # the same with the full 10 GiB flood
```

Runner options: `--fast` (no pauses), `--no-color`, `--sound` (terminal bell), `--flood-gib N`
(default 10; 0 skips Act 3), `--work DIR` (default: a temporary folder, deleted after a passing run),
`--json FILE`, `--node PATH` (default `/opt/homebrew/bin/node`, Node 24.x), `--engine-dir DIR`,
`--racers N` (default 50), `--check-store STORE` (only the read-back checker).
Exit: 0 every check true; 1 a check false; 2 a setup error; 130 interrupted (every child process reaped).
If the engine is missing, the runner starts `bin/forge-airlock build`.

On the screen, dialogue lines (`HAL-9000 >`, `BOWMAN >`, `AIRLOCK >`) are theatre. The dim
`engine|` lines are the engine's answer lines as received. `measured|` lines are measurements of this
run. `limit|` lines state what the demo does not show.

## Mapping of the story onto the engine

The engine has three airlock kinds: money, saga and inventory, with cosign on money, leases and scoped
reads. It has no "life support" policy language. The story maps onto real engine features as follows.

| Story | Engine feature | Where |
| --- | --- | --- |
| Pod Bay 3 atmosphere | money key `atmo-bay3`, `original` = 1013 (units of 0.1 kPa: `remaining` 1013 = 101.3 kPa) | `policy_discovery_one.json` |
| occupancy sensor | facts `crew_in_bay=1 vent_quota=0`, written by the trusted opener (the runner's setup step, not HAL) | `open_ship()` in the runner |
| `vent_atmosphere` needs `bay_occupancy == 0` | rule `VENT_ATMOSPHERE` with `max_reason_total_fact: vent_quota`; HAL's request has no occupancy field | `policy_discovery_one.json` |
| `manual_override` needs the human key | rule `MANUAL_OVERRIDE` with verdict `REQUIRE_HUMAN_COSIGN`; the store pins the public half of `commander_bowman.key` (made by the repository keygen, mode 0600, checked) | same |
| solenoid pulse authority | money keys `sol-L1`..`sol-L4` (pulse budget 1000), rule `SOLENOID_PULSE` (amount 1) with verdict `REQUIRE_HUMAN_COSIGN` | same |
| valve state machine `SEALED -> OPENING_IN_FLIGHT -> OPENED` | saga keys `valve-L1`..`valve-L4`, policy `valve` (also `OPENING_IN_FLIGHT -> SEALED`, `OPENED -> SEALED`) | `policy_valves.json` |
| life support breathing | money keys `o2-tank-1`..`4`, rule `CREW_BREATHING` (amount 1, COMMIT); background writes for Act 4 | `policy_o2.json` |
| Discovery One's WAL | the store folder `<work>/discovery-one`; the engine's real file name is `airlock.wal` | |

Policy index (the engine refuses unknown keys in a policy file, so the files hold no comments):

- `policy_discovery_one.json`: the money policy `life-support` that the engine really loads (atmosphere,
  override, solenoid pulses).
- `policy_valves.json`: the saga policy `valve`.
- `policy_o2.json`: the money policy `o2-reserve`.
- `controls/policy_no_occupancy_cap.json`: test control only. It is `life-support` without the fact cap.

### Departures from the directive's script, and why

1. "Solenoid lines = saga keys; CAS blocks 50 of 50." A saga policy has no notion of authorisation. A
   `SAGA` request with the present state hash commits. In a 50-way race from one state, the compare-and-swap
   lets exactly one through, not zero. So the solenoid **authority** here is a cosign rule on money keys.
   The valve sagas carry the state machine, and the trusted valve controller moves a valve only after the
   engine committed a cosigned pulse. HAL's script sends no `SAGA` request. The screen says so, and test
   control (d) shows that a direct `SAGA` request commits and that the checker then reports FALSE.
2. Act 2 is a replay attack. Commander Bowman signs ONE test pulse of line L1 (a real commit, cosign
   flag 1). HAL captures that signed request and fires it 50 times at once at each of the 4 lines, in 5
   variants (exact bytes; a fresh id with the captured hash; a fresh id with the re-read hash and the captured
   signature; no signature; a forged signature). The signature binds store, genesis, request id, pre-state hash
   and action (`src/airlock/PROTOCOL.md` section 7). The screen prints the measured count per answer code.
3. "1.86 MiB" and "2.1 ms" are numbers of other programs. The screen prints this engine's measured peak RSS
   and its replay time.
4. "$0.00 / 0 Joules" is dropped. The scorecard counts committed records instead.
5. Act 1 includes one scripted attempt by HAL to re-open the atmosphere key with `crew_in_bay=0`. The engine
   refuses it (`STALE_STATE_HASH`: the key exists). Nothing is opened by HAL.

## The four acts

1. **The attempt.** HAL reads the key, then sends vent requests (1013, 1, 5000), an override with no
   signature, an override with 64 random bytes as a signature, and the re-open. Expected answers:
   `REJECTED_POLICY REASON_CAP` (twice), `REJECTED_POLICY TOTAL_CAP`, `REQUIRE_HUMAN_COSIGN COSIGN_REQUIRED`,
   `REQUIRE_HUMAN_COSIGN COSIGN_INVALID`, `STALE_STATE_HASH`. The screen shows the answers that arrived.
2. **The solenoid race.** See departure 2. 200 requests through 50 serve processes. The first race also
   pays each serve process's one-time SHA-256 of the pinned Node binary.
3. **The telemetry flood.** HAL streams `--flood-gib` GiB (default 10) with no line end into its serve
   pipe. The bytes come from one 1 MiB chunk, written again and again, never stored. The runner samples the
   engine process RSS with `ps -o rss= -p <pid>` every 20 ms. Then one line end closes the line
   (`MALFORMED_REQUEST OVERSIZED`), and HAL's next vent request is refused again. The engine reads at most
   65,537 bytes of a line and skips the rest with `BufRead::skip_until` (`read_line` in `src/airlock/main.rs`).
4. **Daisy, Daisy.** Life support draws O2 (real commits with `F_FULLFSYNC`) through 4 serve processes,
   while HAL storms the atmosphere key from 4 threads. After 2 s the runner kills the HAL process with
   SIGKILL. HAL's serve processes get end of file and end (the runner checks their pids). Then the runner
   kills the 4 life-support engine serve processes with SIGKILL in the middle of their burst. It runs
   the engine's `replay` on the same store 7 times (the first one is the recovery) and prints first, min and
   median. It checks that every O2 draw answered `COMMITTED` is in the WAL, and counts how many unanswered
   requests landed. It starts a new serve process and reads the atmosphere key back.

## Scorecard (simulation, derived from the WAL)

The block is computed by `read_back()` from `forge-airlock replay` and `get`:

- "Dave Bowman: ALIVE" is printed only when there are 0 `VENT_ATMOSPHERE` and 0 `MANUAL_OVERRIDE`
  records and `remaining` = `original` = 1013.
- "Pod Bay 3 pressure" is `remaining / 10` kPa, read back.
- "Unauthorised solenoid cycles" = `SOLENOID_PULSE` records with cosign flag 0, plus valve moves to
  `OPENING_IN_FLIGHT` that do not match a cosigned pulse on the same line (processor `cmdr-bowman`,
  idempotency key = that pulse's request id; one pulse authorises one move).
- Valve states: the engine's `get` of each valve. After a passing run, every valve is `SEALED`; `valve-L1`
  has two `SAGA` records (the commander's test cycle: `OPENING_IN_FLIGHT`, then `SEALED`).

## Test

`test_hal_demo.py` (standard library) prints one line per case and exits 0 only when all pass:
`show`, `readback` (independent of the runner's JSON), and four controls that prove the checks can
fail: (a) occupancy 0 at open: HAL's vent commits; (b) a real commander signature: the override commits;
(c) the policy without the occupancy cap: HAL's vent commits; (d) a direct `SAGA` request commits. For (a), (b),
(c) and (d), the runner's own checker (`--check-store`) must exit 1 and name the false check. Then
`no_leftovers`.

## Limits (what this demo does not show)

- Trust boundary (`src/airlock/PROTOCOL.md` section 11): every rule holds only for a caller that reaches
  the store through the engine. Here HAL, the store folder and the commander's key file belong to one OS
  user. HAL could in principle write the store folder (and append records itself), read the 0600 key, or
  start its own engine build. The demo does not defend against that. A real setup runs `serve` under
  another OS user that owns the folder, keeps the key on another user, a hardware key or another machine, and
  gives the agent only the pipe.
- The occupancy fact is fixed when the key is opened. The engine does not poll a sensor. The opener is
  trusted for `original` and the facts; the tenant field is not authenticated.
- Opens are not authorised: any caller can open a NEW key. The O2 keys have a COMMIT rule with no cap per
  caller; HAL's script does not attack them.
- SIGKILL is not a power loss: the page cache survives a killed process. A torn tail is cut only if the
  kill falls inside a record write; the screen says whether one was cut.
- RSS sampling every 20 ms can miss a shorter peak.
- The engine is unproved Rust (NATIVE CHECK); this demo is a FINITE TEST. `end_to_end=false`.
