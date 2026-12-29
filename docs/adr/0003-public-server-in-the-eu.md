# A small public server in the EU, not a NAS

Decided 2026-12-21 (#52); NAS support ends with #119.

The coach began on a NAS reachable only over Tailscale. That can't serve several circles: owners and caregivers won't run Tailscale, and caregivers need web pages. It runs on one small Hetzner server in Germany behind HTTPS, which is reasonably close to the people using it and keeps the data in the EU.

## Consequences

- The provider's daily backups, 7 kept, are the only ones. A nightly encrypted copy elsewhere, with restore drills, was proposed and turned down.
- Data is therefore gone from backups about 7 days after it is deleted, and the privacy notice says so.
