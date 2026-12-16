# IRIS AUTONOMY
Date: 2026-11-29  
Executor: Aria  
Reviewer and technical support: Dushich  
Recipient: Iris

## Objective

Complete Iris as an autonomous, physically embodied Noob whose sensory and execution infrastructure resides on ESP32 and NanoPi Neo, while her autonomous agent, coding agent and memory reside on Nexus.

Reuse `common/autonomy` and the existing NoobRuntime wherever possible.

## Phase 1: Sensory infrastructure

### IRIS-01: Neo senses service
- Continuously collect ESP32 detector events through USB NRP/1.
- Collect Neo system and service logs.
- Collect hardware and connectivity status.
- Report detector queue overflows.
- Support references to captured images and audio.
- Normalize observations with timestamps, sources and unique event IDs.

### IRIS-02: Durable event delivery
- Implement persistent buffering on Neo.
- Deliver observations to Nexus through an authenticated connection.
- Implement acknowledgment, deduplication and reconnection.
- Preserve observations during Nexus outages.
- Report any data loss explicitly.

### IRIS-03: Connectivity resilience
- Monitor USB, Ethernet and other available connections.
- Recover automatically from USB disconnection.
- Preserve local functionality during network outages.
- Retain BLE and UART as alternative control and recovery paths.
- Prevent reboot loops.
- Keep unauthenticated NRP/1 endpoints isolated.

## Phase 2: Autonomous intelligence

### IRIS-04: Nexus autonomy instance
- Instantiate Iris using `common/autonomy`.
- Reconcile `common/autonomy/config/iris.json` with the current `/noobia` layout.
- Establish independent services, databases and agent identity.
- Reuse existing common components rather than duplicating Lynx-specific implementations.

### IRIS-05: Sensory interpretation
- Create Iris's sensory regex database.
- Implement counters, priorities and IGNORE rules.
- Support time-based, count-based and priority-based dispatch.
- Deliver unmatched observations to Iris or optionally Aigel.
- Preserve raw observations independently of interpretation.

### IRIS-06: Inference routing
- Connect Iris's agent to Ada.
- Verify local inference.
- Configure and verify cloud fallback.
- Preserve pending sensory windows while inference is unavailable.
- Prevent observations from being lost during inference congestion.

### IRIS-07: Agent identity
- Establish Iris's AGENTS.md and personality.
- Describe her physical capabilities and distributed embodiment.
- Provide knowledge of available sensory and actuator tools.
- Establish her role as Noobia's guardian.
- Allow Iris to initiate actions in response to observations.

## Phase 3: Physical autonomy

### IRIS-08: Autonomous hardware tools
Extend existing MCP infrastructure with typed, bounded tools for:

- Camera capture and image retrieval.
- Microphone sampling and recording.
- Temperature, humidity, light and distance readings.
- ESP32 and Neo LED control.
- OLED display control.
- Audio output.
- IR reception and transmission.
- Hardware and runtime status.
- Available detector threads and sequences.

Separate ordinary actuator tools from firmware, configuration and deployment tools.

### IRIS-09: Action feedback
- Assign unique action IDs.
- Return command results to Iris's sensory pipeline.
- Report execution failures and asynchronous completion.
- Correlate observations with the actions that produced them.
- Prevent uncontrolled feedback loops.

### IRIS-10: Local automation
- Implement a persistent regex-to-script automation database on Neo.
- Allow Iris to create, modify and remove automation rules.
- Execute local reactions independently of Nexus.
- Support bounded execution, cancellation and logging.
- Expose automation results through the senses service.

## Phase 4: Coding autonomy

### IRIS-11: VM assembler and validator
- Implement an assembler for the existing NoobRuntime instruction set.
- Generate deployable bytecode from readable source.
- Validate instruction encoding, bounds, native function references and control flow.
- Provide useful compilation and validation errors.
- Test against the existing VM program catalog.

Keep this implementation reusable across ESP32 Noobs.

### IRIS-12: VM deployment tools
- Compile and validate programs.
- Upload programs remotely.
- List, inspect and manage stored programs.
- Start and stop programs.
- Inspect native threads and sequences.
- Back up and restore the previous active program.
- Verify behavior following deployment.

Respect the current single-active-VM architecture. Support multiple behaviors through native threads and sequences rather than redesigning the runtime unnecessarily.

### IRIS-13: Neo service deployment
Provide Iris's coding agent with tools to:

- Inspect existing Linux services.
- Develop new services.
- Deploy and test scripts.
- Install, enable, disable and restart services.
- Inspect service logs.
- Restore previous working versions.

Establish versioning, staged deployment and recovery procedures.

### IRIS-14: Iris coding agent
- Instantiate an independent coding agent on Nexus.
- Provide remote access to Iris's assigned hardware.
- Expose the VM assembler and deployment workflow.
- Expose Neo service management and automation tools.
- Allow the autonomous agent to request development work.
- Return coding and deployment results into Iris's sensory pipeline.

Iris should be able to develop persistent capabilities for herself, not merely perform individual actuator commands.

## Phase 5: Memory and maintenance

### IRIS-15: Persistent memory
- Create Iris's timestamped long-term memory database.
- Support semantic search.
- Track processed and unprocessed observations.
- Restore relevant context at agent startup.

### IRIS-16: Journal
- Maintain Iris's own JOURNAL.md on Nexus.
- Record discoveries, experiences and development.
- Prepare compatibility with Argus's journal collection protocol.
- Activate collection when the existing Argus pause is lifted.

### IRIS-17: Self-repair
Implement the established recovery hierarchy:

1. Deterministic health checks and scripted repairs.
2. Aigel diagnostics.
3. Aria escalation.

Preserve known-good configurations and recovery paths.

## Phase 6: Hardware completion

### IRIS-18: Remaining verification
- Confirm audible speaker output.
- Verify all external LEDs.
- Confirm physical Neo IR reception.
- Verify IR transmission against authorized equipment.
- Investigate the original Hall sensor.
- Test USB unplug/replug recovery.
- Test prolonged BLE, Wi-Fi and USB coexistence.
- Verify detector and VM behavior under sustained operation.

Do not block the software autonomy work on nonessential peripherals.

## Phase 7: Autonomy acceptance

### IRIS-19: First autonomous experience
Demonstrate the complete pipeline:

Physical event → ESP32 → Neo senses → Nexus → sensory interpretation → Iris agent → actuator action → sensory feedback.

The action must be chosen by Iris rather than predetermined by the test.

### IRIS-20: First autonomous development
Demonstrate Iris independently identifying a desired new behavior, requesting her coding agent to implement it, deploying it, observing its operation and recording the outcome.

### IRIS-21: Resilience acceptance
Verify that:

- Neo continues collecting observations when Nexus is unavailable.
- Existing local automations continue operating.
- Pending observations are delivered after reconnection.
- Iris resumes autonomy without losing her persistent state.
- Failed deployments can be rolled back.
- Physical actions remain bounded and locally stoppable.

## Implementation instructions

Read the current Iris project specification and existing common infrastructure before implementation.

Audit each backlog item against existing code before creating new components.

Preserve working firmware and existing recovery routes. Firmware modifications should be undertaken only when an identified requirement cannot be satisfied through existing interfaces.

Register tasks in Nexus Forge, respecting dependencies and recording verification results.

Begin with IRIS-01 through IRIS-03.
