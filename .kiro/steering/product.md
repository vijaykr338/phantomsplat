# PhantomSplat — Product Steering

## Identity
- Product: PhantomSplat
- Tagline: See Beyond the Scene.
- Category: Conversational spatial intelligence for 3D Gaussian Splatting (3DGS).
- Primary demo scene: InteriorGS Milano Living.

## Vision
Turn a visually reconstructed 3D environment into an interactive, spatially queryable environment. Users explore a scene, select objects, ask natural-language questions about objects and spatial relationships, and see grounded results visualised in the viewer.

PhantomSplat is not a generic chatbot beside a 3D viewer. The 3D environment is the primary experience; conversation is the interface for querying it.

## Core principle
**LLM interprets. Geometry calculates. Viewer visualises.**
- The LLM interprets natural language and proposes a structured query plan.
- The backend validates and executes supported operations against scene annotations and geometry.
- The viewer visualises returned object IDs and actions.
- Never present an LLM-generated guess as a geometric fact.

## Primary experience
1. Explore a loaded 3DGS scene.
2. Select an object in the viewer or Scene Explorer.
3. Ask a question in PhantomChat.
4. Resolve explicit references and relevant conversational context.
5. Execute deterministic spatial operations.
6. Explain the actual result.
7. Highlight or focus returned objects.

## Product priorities
1. Reliable end-to-end demo flows.
2. Clear visual feedback connecting answers to the 3D scene.
3. Accurate object identity, counts, distances, and relationships.
4. Polished, uncluttered workspace.
5. Explainability through query plans and spatial evidence.

## Demo-critical capabilities
Prioritise:
- Object lookup and category counting.
- Finding objects on a specific table.
- Nearest-object queries with grounded distances.
- Table-and-chair seating analysis.
- Ranking tables by associated chair count.
- Compositional query: find the table with the most chairs, then identify objects on its surface.
- Selection context and clickable result-to-viewer navigation.
- Spatial Evidence showing executed operations and returned evidence.

Do not expand scope at the expense of reliability.

## Visual identity
- Premium, professional dark workspace.
- Deep charcoal and near-black surfaces.
- Spectral violet primary accent.
- Cyan for query matches, amber for ambiguity, muted grey for unselected objects, red for errors.
- Restrained glow, translucent overlays, clean typography, deliberate motion.
- Subtle Phantom / ghost-in-the-machine influence.

Avoid cartoon ghosts, pumpkins, excessive Halloween decoration, generic SaaS dashboards, and excessive neon.

## Honest capability claims
Distinguish implemented-and-verified, implemented-but-unverified, and planned capabilities. Never describe a planned feature as implemented or claim universal reliability based on one successful query. Describe the actual supported scene annotations and operations.
