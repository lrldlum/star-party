# Future Live View Auto Post

Owner approval of samples is required before any integration. Put an **Auto Post** action next to the current stretch controls. Show a separate processed-preview tab with the source stack version and a FITS export. Keep the normal live preview available while processing.

Take an immutable, versioned snapshot plus coverage and calibration provenance at the current stack generation. Keep the acquisition lock only long enough to acquire a snapshot handle. Detector-coordinate flats and darks belong before registration. A registered stack should inherit calibration provenance from ingest. If raw subs are available and require calibration, a future offline reprocess can rebuild a private stack from copies. Skip detector-coordinate calibration on a registered snapshot.

Use queued, snapshotting, calibration check, cropping, background, PSF correction, stretch and complete states. Surface failure and cancel separately. Cancel cooperatively between steps and tiles and discard partial output. Tag jobs with snapshot version so an obsolete job cannot replace a newer preview. Optional re-run after N accepted subs should coalesce requests, cap the queue at one pending job, and debounce against continuous arrivals.

Run on a background worker with ingest priority and a separate GPU budget. Stream priority is advisory and cannot preempt long kernels. Bound tile sizes and in-flight memory, yield between tiles, and defer or fall back to CPU when ingest is busy. Test worst-case latency before enabling GPU concurrency. Keep status and preview controls consistent with night red mode and avoid high-luminance flashes in progress, cancel and error states.
