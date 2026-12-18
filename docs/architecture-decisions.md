# Architecture decision records

[Architecture overview](architecture.md) · [C4 diagrams](architecture-c4.md)

**Implemented** records behavior present in the code.
**Proposed** records an option for maintainer review. When a
proposal is agreed, capture the decision and its trade-off here and update the
relevant diagram as part of the implementation.

## ADR-001 · Select the station protocol at client creation

**Status** · Implemented in v0.6.2b16

**Context.** Home, Installer and Enduser differ in station routes, request
shapes, account authentication and device capabilities. All use the same
transport, error handling and HTTPS checks.

**Decision.** Select station endpoints and the User-Agent when constructing the
client. Use explicit branches for real behavioral differences, such as Enduser
station classification and payload normalization. Keep monitoring access
restrictions independent of endpoint selection.

**Alternatives and consequences.** Leaving every route inline makes readers
piece together a profile across multiple methods. Three independent clients
make profiles easy to locate but duplicate the common request lifecycle or
require a larger class hierarchy. The selected design keeps routing visible
together and leaves clearly different behavior near the relevant operation.

[Client initialization](../custom_components/hoymiles_home/api.py) ·
[Enduser parser](../custom_components/hoymiles_home/enduser.py)

## ADR-002 · Share request pacing across stations

**Status** · Implemented in the v0.6.2b16 baseline

**Context.** One set of credentials can configure multiple station entries.
Independent coordinators can refresh concurrently, and monitoring profiles have
different session credentials and capabilities.

**Decision.** Share login coordination, HTTP start spacing, concurrency and
server pauses for configured stations with identical credentials. Keep tokens
and authentication routing separate per account profile. Each coordinator
continues to own its station-specific schedules.

**Alternatives and consequences.** Independent station clients are simpler to
instantiate, but they can stack requests from the same account. A global
budget across unrelated accounts would throttle independent installations.
The account boundary lets one server pause defer all configured stations for
that account and still isolates the session state for each profile.

[Account runtime](../custom_components/hoymiles_home/cloud_runtime.py) ·
[Budget tests](../tests/ha/test_request_budget.py)

## ADR-003 · Confirm writable settings before reporting success

**Status** · Implemented in the v0.6.2b16 baseline

**Context.** The cloud can accept a command before it is applied. Some edits
send companion fields, and permissions or a target can change during preflight.

**Decision.** Require the relevant Home feature opt-in, validate the target,
read settings under the related lock, preserve companion values and recheck
permission and target before sending. Send a change once and confirm it with
bounded status polling where required and settings readback. For sleep/wake,
confirm the job outcome after verifying a fresh target and report only what that
outcome establishes.

**Alternatives and consequences.** Optimistic updates show quick feedback but
can publish state the device never applied. Resending on a timeout can repeat a
command already accepted by the cloud. Confirmation costs additional reads and
can leave the outcome unknown. A local lock cannot rule out app edits.

[Settings manager](../custom_components/hoymiles_home/device_settings.py) ·
[Sleep/wake manager](../custom_components/hoymiles_home/sleep_controls.py)

## ADR-004 · Extract the Home command protocol

**Status** · Implemented for charge/discharge cutoffs after v0.6.2b18

**Context.** Finding and changing Home command routes currently requires
reading `api.py` alongside station discovery, login, telemetry and HTTP
transport. Feature managers already own setting locks, permission checks,
preflight and readback.

**Decision.** `home_commands.py` builds and interprets action-1537 cutoff
requests and owns bounded mobile station status polling. The cloud client
supplies submission and polling through its existing entry points. That
transport applies authentication, account pacing and permission and target
guards. Both HTTP bodies and embedded payloads use the bounds in
`cloud_json.py`. `DeviceSettings` owns the lock, fresh preflight and readback.

**Alternatives and consequences.** Keeping the methods in `api.py` avoids a
module boundary but keeps unrelated paths in one large file. Splitting into
three full profile clients would change more call sites and add a common
transport abstraction without clarifying the Home feature workflow. The
extraction adds one step from the client entry point to the command module and
keeps command status decoding together for all mobile station setting jobs.

**Acceptance criteria.**

- A reviewer can locate the command payload, job confirmation, preflight and
  readback ownership starting from the entity's normal entry point.
- Existing synthetic tests verify the same route, payload, request count,
  target checks and error behavior, including no repeated writes.
- Monitoring profiles retain their read-only route restrictions. Entity IDs,
  stored options, polling and account pacing retain their current behavior.

[Command protocol](../custom_components/hoymiles_home/home_commands.py) ·
[Cutoff transport and control tests](../tests/ha/test_app_cutoffs.py)
