# Decision: how a workers module holds its lease

**Status:** DECIDED 2026-12-27, under "Decide, don't block". Rob can reverse it.
Bead opensrm-6aww. It fills in item 3 of
[workers-event-triggered-reconcilers.md](workers-event-triggered-reconcilers.md),
which says a module runs only while it holds its lease and leaves open what
that means in the runner.

**Context:** core has named leases since 5.3.0 (`POST`, `GET` and `DELETE
/leases/{name}`, opensrm-s85o). Core's clock sets the expiry, and an expired
lease is no one's. Record ids are derived since workers 8.2.0
([workers-derived-record-ids.md](workers-derived-record-ids.md)), so a
takeover that repeats work leaves one record.

## Decision

1. **One lease per module, named `workers:<module>`,** where `<module>` is the
   name its state is saved under. A process takes each lease separately, so two
   processes may hold different modules.
2. **The holder is `<instance-id>/<random>`, new for each process.** Core treats
   a repeat by the same holder as a renewal. Two processes left on the default
   `--instance-id` would otherwise both hold every lease.
3. **Times:** a lease lasts 30 seconds and is renewed every 10. A module stops
   25 seconds after its last successful renewal was *sent*, so it stops before
   core lets anyone else in, whatever the two clocks say. A standby asks every
   5 seconds. After a crash another process takes over within 35 seconds.
   After a clean stop the lease is released, and it takes 5.
4. **Renewal has its own task.** A cycle can outlast the lease (a model call, a
   webhook that is retried), and must not lose it by being slow.
5. **State is restored after the lease is taken, never before.** The last
   holder may save until then.
6. **A module that loses its lease is stopped and thrown away.** Its cycle is
   cancelled and its state is not saved. When the process gets the lease again
   it builds a new module and restores that from core: a restore does not clear
   what a used module already holds. A lease that lapsed and was taken again by
   the same process counts as lost, since another may have held it in between.
7. **An approved action runs only after core confirms the lease.** respond
   writes its "started" marker, reads the approval again, renews the lease, and
   only then calls the handler. If core does not answer "renewed", nothing
   runs. A process that takes over restores after that marker was written, so
   it sees the marker and hands the incident to a person.
8. **Shutdown keeps the leases until the final save is done,** then releases
   them.
9. **No lease, no work, and no switch to turn it off.** With a core older than
   5.3.0 the modules do not run, and the log says which version is needed. That
   makes this a major release of workers. The meta-package already requires a
   newer core.

## Rejected

- **Exit the process when a lease is lost,** as Kubernetes controllers do. They
  hold one lease per process. Here one lost lease would stop nine healthy
  modules, and a core outage longer than the lease would restart every worker.
- **Run without a lease when core has no lease route.** A 404 from a proxy while
  core restarts looks the same, and would start a second copy of a module.
- **One lease for the whole process.** Simpler, but `serve --modules` could then
  not split modules between processes that also stand by for each other.
- **Renew at the start of each cycle instead of from a task.** A cycle longer
  than the lease would lose it.

## Not covered

- **A paused process can still write.** One that is frozen for longer than its
  lease and then resumes may finish a request it had begun. Derived ids and
  item 7 cover records and actions. A late save of module state could still
  overwrite the new holder's, because core does not check the lease on
  `/component-state`. The runner checks its own deadline before each save, which
  leaves a small window. Closing it needs a check in core (opensrm-3fw1).
- **Measure's breach ids stay random,** so two evaluations in that window give
  two breaches.
- **Leases per service** (several processes sharing one module's work) stay
  deferred, as in the parent decision.

## When the decision unwinds

If core moves to a store with its own leader election, the runner takes leases
from that instead. The rules in items 5 to 8 stay.
