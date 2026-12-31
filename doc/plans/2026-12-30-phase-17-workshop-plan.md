# Phase 17, the workshop: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet. File names are
checked again when its turn comes.

**Goal:** a 3D model glows in the middle of the screen; the user turns it, cuts it, takes it apart, asks
about it, and says "make it lighter".

**How, in short:** the server reads and calculates, the screen only draws. JARVIS has a real
optimisation for flat parts today (`skills/figures.py`); this phase adds a real one for solid parts and
shows both in 3D.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 17 and choice 10.

## Rules for this phase

- Every number shown is calculated, and says from what: material, load, where it's held.
- Every result carries "First check, confirm before making the part."
- Very heavy work runs on a rented GPU: price first, only after a yes, inside the monthly limit
  (`core/spend.py`, Phase 15).
- Reading a file never runs anything that's in it.

**New library:** `trimesh` (MIT). Nothing else to draw with: three.js is in `ui/vendor/`.

---

## Part 1. Opening a model

**New `core/solid.py`:** `load(path) -> Solid` for STL, OBJ and GLB. `Solid`: parts (name, mesh), size,
volume, watertight or not. `to_glb(solid, max_triangles=200_000)` for the screen: lighter for drawing,
the original for calculating.
- STL has no units. JARVIS assumes millimetres, says so, and "it's in inches" corrects it.
- One STL with separate bodies is split into parts, named "part 1", "part 2".
- Files come from the server's projects, the laptop when it's on, or the phone. `path_is_allowed()`
  first. Over 200 MB: refused with a sentence.
- STEP files, which most CAD programs save, need a heavier library. Tried on the server in this phase;
  if it doesn't work well, the user saves as STL.

**Tests** (`tests/test_solid.py`)
- [ ] A cube of 10 mm: 1,000 cubic millimetres, 6 sides, watertight. As STL, OBJ and GLB.
- [ ] A cube with a side missing: "not closed", and no weight is given.
- [ ] Two bodies in one file: two parts.
- [ ] A damaged file, an empty file, text called `.stl`: a sentence each.
- [ ] A GLB that points to a file outside itself: that isn't loaded.

## Part 2. On the screen

**New `ui/jarvis/workshop.js`**, a panel kind `model` of Phase 14: glass and light lines, the living brain
steps back to the edge.
- Turn, enlarge, spread the parts, cut along a plane, one part alone, see through, measure between two
  points, back to the start.
- By voice in code (`skills/workshop.py`, `model_order(text)`): "turn it left", "spread it", "cut it in
  the middle", "only the bracket", "how wide is it". By hand through Phase 16. By mouse too.
- Colours for stress, heat and movement, always with a scale and its unit.

**Tests** (real page)
- [ ] 200,000 triangles: 30 pictures a second on the laptop, else a lighter copy.
- [ ] Spread and back: every part where it was.
- [ ] Measured edge of the 10 mm cube: 10.0 mm.
- [ ] 20 spoken orders, each does its thing; "cut the meeting short" does nothing here.

## Part 3. Asking about it

- "What is this part?": the part under the hand or the pointer, else the one in the middle. The answer
  uses its name in the file, size, volume and a small picture of the screen.
- If the file has no names JARVIS says what it looks like and that it's a guess.
- Weight only with a material; it asks for the material once and remembers it for this model.

**Tests:** [ ] an unnamed part: the word "looks like" is demanded by the prompt and the numbers come from
`Solid`. [ ] No material: no weight.

## Part 4. JARVIS's own designs in 3D

- "Show me the brake caliper": the run of `figures.optimise`, its outline drawn out to the real
  thickness, with stress (`von_mises`) and heat (`temperatures`) as colours. It says that the calculation
  is flat (2D) and the depth is drawn on.

**Tests:** [ ] the volume of the 3D shape is that of the run, within 2%. [ ] The highest stress on the
scale is the run's.

## Part 5. "Make it lighter"

**New `core/voxel.py`:** the solid is filled with small cubes and calculated properly in 3D.
- `voxelise(solid, size_mm)`, `solve(grid, material, held, loads) -> Result`, `lighten(grid, keep=0.6)`
  (the same method as the flat one).
- Before it starts JARVIS needs three things and asks for what's missing: where it's held, where the
  force acts and how much, the material. The user points or clicks: "held here", "2,000 newtons down
  here".
- Holes and faces that are held or loaded stay as they are.
- Up to about 50,000 cubes on the server, in the background, with its steps in the window. More: a
  quote for the GPU.
- Result: old and new side by side: weight, highest stress, how far it bends. The new one can be saved as
  STL.

**Tests**
- [ ] A bar held at one end, against the textbook formula: bending within 5%, stress within 10% away from
      the corner.
- [ ] Finer cubes come nearer to the formula.
- [ ] Forces and what holds them add up to zero.
- [ ] The lighter part keeps what must stay, and its weight is what was asked, within 2%.
- [ ] Nothing holds it: JARVIS asks, instead of calculating nonsense.
- [ ] Stress above the material's limit is said first.
- [ ] The GPU: price said, "no" means nothing was started; after a crash the machine is deleted.

## Part 6. Data in 3D

- Panel kinds `globe`, `network` and `chart3d`, from the user's tables (`skills/data_science.py`). A flat
  chart stays the first choice when it's easier to read; 3D when asked for.

**Tests:** [ ] the points on the globe are where they belong (Pune, Tokyo, Rio). [ ] The numbers under
the pointer are the table's.

---

## Things most likely to go wrong

1. A nice picture of a wrong result. Hence the textbook tests, the assumptions on the screen, and the
   line on every result.
2. Models that aren't closed: common. JARVIS offers to close small gaps and says what it changed.
3. Wrong units: a bracket 25 times too big. The size is said on opening: "It's 120 by 40 by 60
   millimetres."
4. Very small walls with too few cubes: at least three across the thinnest wall, or it says the result
   isn't reliable.

## Tokens

Orders and numbers: none. Questions about a part: one small picture and a short answer.

## Done when

The user loads their own model, takes it apart by hand and voice, and explains it to someone from the
screen.

## What the user tests

1. A model of their own, opened, spread, cut, measured.
2. "What is this part?" on three parts.
3. The caliper with stress and heat.
4. "Make it lighter" on a simple bracket whose answer they can judge.
