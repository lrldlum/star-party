# P2-2b rig results (loopback 28700-28990 only, nice 19; fake egress proxy; never 8791 / 784x / 785x)

Metric: seconds from the egress path returning to the first cloudflared-model connection registering; 5 jitter seeds
+ one no-jitter worst-case backoff run. Model = QA's harness_v2 (15 s dial deadline, per-conn + supervisor backoff).
Configs: B0 = 0ad4ead forwarder, default retries, no watch (QA baseline; reproduces QA's numbers);
B1 = what is live: 0ad4ead forwarder, default retries, blind /ready watch (15 s polls, 2 fails, 90 s gap);
N1 = new forwarder only; N2 = new forwarder + --retries 2; O3 = OLD forwarder + --retries 2 + path-aware watch;
N3 = full fix (new forwarder + --retries 2 + path-aware watch); c12 = cloudflared restart modelled at 12 s, not 3 s.
- rig1.txt: B0/B1/N1/N2 and an early N3 (grace 0). rig2.txt: O3 and early N3c12.
- rig4.txt: N3 with grace 5 / 3 s polls (superseded), B1 and O3 at a 10 s hole.
- rig5.txt: FINAL N3 (grace 3 s, 1 s /ready polls after the path returns, 5 s probes while dark).
real_cloudflared_*.json: real cloudflared 2026.11.1, throwaway random tunnel id, fake loopback edge that closes every
connection: gaps between dials (r2 = --retries 2, rdef = default). final-tests.log: all selftests + fails-before matrix.
