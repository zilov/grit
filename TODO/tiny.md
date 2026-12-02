# Tiny TODOs

Small fixes and improvements — close in one batch when still relevant.

---

- [ ] **finalize-qc publishes a stale Hi-C map silently** — RC-4924: the hap1
  map published to NFS (Nov 4) had been built from an older assembly, while a
  newer canonical FASTA existed. The map is built from the FASTA, so its mtime
  should be later; when a haplotype's `find_canonical_map()` is older than its
  `find_canonical_fa()`, finalize-qc should warn (not fail).

- [ ] **Recuration for hap2** — `pretext-to-asm-recurate --hap2` /
  `post-curation-recurate --hap2` exist but hap2 recuration is not set up for
  real use yet. It is a rare case, so tutorial 4 only recurates hap1; add a hap2
  lesson back once this works.
