# TODO

What is done, what is next, and what is deliberately left for later. Finished work moves to [`CHANGELOG.md`](CHANGELOG.md).

## Next on the release track: R5, onboarding and accessibility

Version 0.8.0 covered the first part: the visual version, the tour, plain wording, a guide with tested examples, and automated accessibility checks.

- [ ] Watch at least three people who have never seen the project use it, and fix what confuses them. All testing so far was done by its developers and by automated tests.
- [ ] Try the page with a real screen reader (VoiceOver and NVDA). So far only automated rules (axe) and keyboard tests have run.
- [ ] Upload a saved memory into the browser demo. Download already works.

## Next on the research track: Phase 9, region descriptors and primitive features

This is what lets the agent use more than overall brightness. The specification is in [`PROJECT_ROADMAP.md`](PROJECT_ROADMAP.md) under "Phase 9".

- [ ] Choose the first primitive features, such as color and edges, and how a place is matched on more than one number
- [ ] Recognize a new photo of the same place, not only the same file
- [ ] Measure it on real photos, and publish the results including the failures

## Known gaps

- The Firestore storage for the web service has run against Google's emulator (by hand, not in CI), never against the live service.
- The Dockerfile and `deploy/cloudrun.yaml` are samples. No hosted web service is operated.
- Only one program at a time should write to a memory folder.
- The dependency audit makes one exception, for a Pillow advisory without a fix (GHSA-rr9w-vmjp-9cg9). It doesn't affect this project. Remove the exception when Pillow is fixed.
- One far-away example stretches a place over everything in between. The page warns about it, but the model can't represent two separate ranges.

---

## Deferred Improvements (Research Track)

- Add richer inspection tooling for rename history details
- Consider richer span models for non-convex locations instead of relying only on inclusive min/max bounds (see Known gaps)
- Consider indexed nearest-neighbor lookup when model counts grow
- Consider richer sensor fingerprints for near-duplicate media rather than exact file matches only
- Consider replacing abstract generated fixtures with richer captured scenes once later phases need stronger realism
- Consider explicit ambiguity handling when shared labels become in-scope
- Consider how replay queues and resurfacing windows should stay inspectable without flooding the operator surface

## Technical Debt

- Runtime persistence is still single-writer JSON and JSONL only
- CLI interaction remains intentionally synchronous and line-oriented
- Name resolution and graph traversal are rebuilt by scanning in-memory structures
- Duplicate v3 labels are auto-suffixed during migration; that policy may need a dedicated UX later

## Research Questions

- When overlapping or contextual labels arrive, should ambiguity be resolved by ranked candidates or explicit clarification prompts?
- Should alias lookup remain case-insensitive once richer language-like labels appear?
- How should label, concept, and future entity nodes share graph-edge semantics without overfitting the ontology too early?
- What region geometry is expressive enough for early salience and attention work without forcing a final segmentation model too soon?
- What is the minimal `reference_frame` and `sensor_origin` contract that still scales to body-relative robot sensing later?
- What is the smallest useful `ExperienceFrame` that still supports chunking, residue, and later attention scoring?
- How should `MemoryUnit` example links, compressed summaries, and reconsolidation windows be inspected without introducing many bespoke memory classes?
