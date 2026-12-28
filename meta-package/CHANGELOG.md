# Changelog

## [7.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v6.0.0...meta-v7.0.0) (2026-12-28)


### ⚠ BREAKING CHANGES

* pip install nthlayer installs nthlayer-workers 9.x, which runs a module only while it holds a lease in core and needs nthlayer-core 5.3.0 or later. Pin nthlayer<7 to keep workers 8.x.

### Features

* meta-package installs nthlayer-workers 9.x (opensrm-knbox) ([19d17d4](https://github.com/rsionnach/nthlayer/commit/19d17d4e575ed831a1f411ed4889a4c174a538c0))

## [6.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v5.0.0...meta-v6.0.0) (2026-12-26)


### ⚠ BREAKING CHANGES

* pip install nthlayer installs nthlayer-workers 8.x, which removes the nthlayer-respond serve approval server and counts an approval only when core stamped who made it. Pin nthlayer<6 to keep workers 7.x.

### Features

* meta-package installs nthlayer-workers 8.x (opensrm-qi59) ([982cbaa](https://github.com/rsionnach/nthlayer/commit/982cbaa695e7753ae8ca13ba4dc69d2227d0991a))

## [5.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v4.0.0...meta-v5.0.0) (2026-12-24)


### ⚠ BREAKING CHANGES

* pip install nthlayer installs nthlayer-workers 7.x, which escalates an approved action whose verify check fails, is empty or is missing, instead of resolving it. Pin nthlayer<5 to keep workers 6.x.

### Features

* meta-package installs nthlayer-workers 7.x · opensrm-or4w ([9536a19](https://github.com/rsionnach/nthlayer/commit/9536a1942de47e8ae9382462cae563e7eba23a96))

## [4.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v3.0.0...meta-v4.0.0) (2026-12-23)


### ⚠ BREAKING CHANGES

* pip install nthlayer now installs nthlayer-core 5.x, whose serve refuses a non-loopback bind without a tokens file or --insecure-no-auth; nthlayer-workers 6.x, whose gate fails closed; and nthlayer-generate 7.x, whose check commands exit nonzero when they checked nothing. Pin nthlayer<4 to keep the previous majors.

### Features

* meta installs core 5, workers 6, generate 7 · opensrm-1yk3 ([675b8b1](https://github.com/rsionnach/nthlayer/commit/675b8b11faf471e594d480878ddc221e4394bc34))


### Documentation

* advisory fold-in for the meta ranges · opensrm-1yk3 ([7e44040](https://github.com/rsionnach/nthlayer/commit/7e440409dd3cba061d7c0c1e90b0e3939011efc9))

## [3.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v2.0.0...meta-v3.0.0) (2026-12-21)


### ⚠ BREAKING CHANGES

* pip install nthlayer now installs nthlayer-generate 6, whose `apply` exits 1 when requested work did not happen (a failing generator, an --only type the manifest does not produce, a discovery error, or a --push-grafana, --push-ruler or --lint that could not run). See meta-package/README.md.

### Features

* meta-package installs nthlayer-generate 6.x (opensrm-tn6r) ([c1dc03e](https://github.com/rsionnach/nthlayer/commit/c1dc03e552290b8ae61123328f5cf4461924f48b))


### Documentation

* fold in tn6r advisory notes (opensrm-tn6r) ([9bebfd2](https://github.com/rsionnach/nthlayer/commit/9bebfd27bea8cb1712394d62a32c021877740bef))

## [2.0.0](https://github.com/rsionnach/nthlayer/compare/meta-v1.0.3...meta-v2.0.0) (2026-12-08)


### ⚠ BREAKING CHANGES

* pip install nthlayer now installs nthlayer-workers 5, whose measure module sends quality_breach and autonomy_change verdicts in the canonical Verdict.to_dict shape: values move from data.<key> to metadata.custom.<key>, the summary to subject.summary. Anyone reading these verdicts from core by data.<key> must read the new places; see meta-package/README.md and nthlayer-workers' docs/upgrading-5.0.md.
* pip install nthlayer now installs nthlayer-generate 5, whose AI-gate recording rules read the A1 section 4.5 nthlayer_* series with no fallback to ai_gate_*. Operators must export the new names; see meta-package/README.md and nthlayer-generate's "Upgrading to 5.0.0".

### Features

* meta-package installs nthlayer-generate 5.x (opensrm-omij) ([fc43b3a](https://github.com/rsionnach/nthlayer/commit/fc43b3ab50b926b34fd7608d44cd80853a0bc259))
* meta-package installs nthlayer-workers 5.x (opensrm-jz03) ([59786fe](https://github.com/rsionnach/nthlayer/commit/59786fe00f5243927f4fb321e096baa69a822a21))


### Documentation

* align CLAUDE.md and meta-package README with the new pitch ([bcf3dcf](https://github.com/rsionnach/nthlayer/commit/bcf3dcfd8a9500bd365a372b9870436278520b67))
* align CLAUDE.md and meta-package README with the new pitch ([28c916c](https://github.com/rsionnach/nthlayer/commit/28c916c343e844a0583a231ca5b47c20f1abe78c))
* name the RANGE check beside the other failures · opensrm-jz03 ([b104574](https://github.com/rsionnach/nthlayer/commit/b1045744f0836ce879a170ec037873cfca835d17))

## [1.0.3](https://github.com/rsionnach/nthlayer/compare/meta-vv1.0.2...meta-vv1.0.3) (2026-11-02)


### Bug Fixes

* **meta:** depend on compatible ranges, not stale exact pins (opensrm-z1kq) ([c13eb48](https://github.com/rsionnach/nthlayer/commit/c13eb48fc75f0f5b8c073b62ad88f2a0c3e198f4))
* **meta:** depend on compatible ranges, not stale exact pins (opensrm-z1kq) ([adfc87a](https://github.com/rsionnach/nthlayer/commit/adfc87a9aee3e3261897a778e46e3151f93e29a4))


### Documentation

* the meta resolve check also flags out-of-range releases · opensrm-z1kq ([4e3a11b](https://github.com/rsionnach/nthlayer/commit/4e3a11b11ce1b402137338f4b47f02f5fc3b84ea))

## [1.0.2](https://github.com/rsionnach/nthlayer/compare/meta-vv1.0.1...meta-vv1.0.2) (2026-10-31)


### Bug Fixes

* ship the Apache-2.0 LICENSE and declare it in package metadata (opensrm-bqfj) ([30d36a6](https://github.com/rsionnach/nthlayer/commit/30d36a66d7b81648476ff467bf1df7dacd367766))
* ship the Apache-2.0 LICENSE and declare it in package metadata (opensrm-bqfj) ([5317311](https://github.com/rsionnach/nthlayer/commit/531731106ce2656ce5f7a7943a6f20a974357fab))
* start core with nthlayer-core serve (opensrm-dww5) ([f171e8f](https://github.com/rsionnach/nthlayer/commit/f171e8f19d0ef01638a77dbd9d90f9990439be0f))

## [1.0.1](https://github.com/rsionnach/nthlayer/compare/meta-v1.0.0...meta-vv1.0.1) (2026-06-17)


### Dependencies

* bump pinned sub-packages to today's PyPI releases ([19e938e](https://github.com/rsionnach/nthlayer/commit/19e938e8682ffbfd616aa9d517802e1db5c733d0))
