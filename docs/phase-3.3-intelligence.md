# Phase 3.3 design note — Observation to Intelligence

## Layer contract

1. **SourceEvent**: what a real external source emitted. Immutable identity `(source, source_event_id)` and preserved payload/provenance.
2. **ResolutionDecision**: which canonical company the observation refers to, including confidence and explanation.
3. **CanonicalSignal**: deduplicated real-world event with one-or-more evidence links.
4. **CompanyIntelligence**: rolling company state across multiple source families.
5. **DerivedSignal**: explainable higher-level output derived from a dimension or multi-source combination.

The analyzer consumes resolved `SourceEvent` rows, not `CanonicalSignal`, to preserve the distinction between evidence and inferred intelligence.

## Confidence model

Transport reliability and evidence reliability are separate dimensions. A connector may be healthy while the evidence itself is weak. The deterministic confidence baseline considers:

- source evidence weight
- number of independent sources
- number of independent source categories
- evidence count

This will later be calibrated against a labeled gold set rather than treated as an absolute probability.

## Future semantic layer

Embeddings/LLMs should be used where they earn their complexity:

- arbitrary-web company candidate generation
- semantic event extraction from unstructured articles/documents
- ambiguity resolution for low-confidence entity matches
- textual change summarization

They should not replace deterministic identifiers, source provenance, temporal state or measurable baselines.
