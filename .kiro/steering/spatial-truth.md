# PhantomSplat — Spatial Truth and LLM Guardrails

## Non-negotiable rule
**The LLM interprets. The geometry engine calculates. The viewer visualises.**

## What the LLM may do
- Interpret natural-language intent.
- Identify likely labels and references from available catalog vocabulary.
- Select supported predicates and operations.
- Construct a structured query plan.
- Resolve conversational language using history and selected-object context.
- Explain backend results.

## What the LLM must never do
- Invent object IDs or labels absent from the catalog.
- Invent counts, coordinates, dimensions, distances, or bounding boxes.
- Assert spatial relationships without backend evidence.
- Claim an operation succeeded when execution failed or was incomplete.
- Describe a different reference object or operation from the one actually executed.

## Grounding requirements
Every spatial claim must be supported by executed results or evidence.

For distance claims, preserve the measured value, metric, coordinate space where relevant, and reference ID.

For relationship claims, preserve subject ID, reference ID(s), predicate, geometry method, threshold/tolerance where relevant, fallback, and ambiguity.

If evidence is absent, say the system could not verify the claim.

## Reference resolution precedence
1. Explicit IDs or object names in the current question.
2. Explicit plural/group references in the current question.
3. Clearly referenced objects from the immediately preceding result.
4. Selected-object context for implicit references and pronouns.
5. Clarification if the reference remains genuinely ambiguous.

Examples:
- Selected table #65 + "What is on it?" → use table #65.
- Selected table #65 + "What is above all tables?" → use all tables, not only #65.
- "Find chairs near the windows" → treat windows as a group when clearly requested.
- "Which table is closest to window #50?" → use window #50.

## Ambiguity and failure
- Preserve ambiguous chair/table associations.
- Do not silently choose among equally plausible references.
- If the user clearly requests a group, evaluate the group rather than asking them to choose one member.
- If a requested operation cannot be represented, explain the limitation.
- If an intermediate step fails, do not report the full query as successful.
- Never substitute all scene objects when a target label/category cannot be resolved.

## Compositional execution
- Each step has a defined operation, input/output type, and validated parameters.
- Preserve intermediate object IDs.
- Later steps consume actual earlier outputs.
- Final answers reflect all executed steps.
- Report partial execution honestly.
- Never fabricate a plausible result to hide a failed step.

## Answer generation
The answer generator receives the original question, validated plan, execution status, structured results, evidence, and ambiguities.

It must summarise only returned objects and measurements, explain references used, distinguish confirmed from ambiguous associations, and explain incomplete/unsupported operations. It must not claim unsupported geometry methods.

## Regression tests
Test plan interpretation, reference resolution, deterministic execution, evidence, viewer action IDs, and grounded explanations. Include plural references, explicit IDs, selected context, empty results, ambiguity, and failed intermediate steps.
