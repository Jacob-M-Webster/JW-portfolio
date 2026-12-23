# Opening scene models

`build_opening.py` makes everything: open it in Blender's Scripting tab and press Run, or run it headless.

    blender -b -P blender/build_opening.py -- --blend

| Option | What it does |
|---|---|
| `--blend` | also saves an editable `blender/opening.blend` |
| `--no-pile` | skips the slow pile physics and keeps the current pile |

**After the name or the arms change** (`ARMS` in `src/scripts/scene/arm.ts`), run these in order:

    node blender/plan_grasps.mjs --queue > blender/queue.json
    blender -b -P blender/build_opening.py
    node blender/plan_grasps.mjs 14

The last one plans every pick-up and checks that no two arms touch. It takes about two minutes. If it reports
crowding left above 0, run it again with a higher number, or adjust the arm positions.

**Editing by hand:** change anything in `opening.blend`, but keep the object names and origins. Then export the
nine parts as glTF binary to `src/scripts/scene/opening.glb` with *Selected Objects*, *Apply Modifiers* and
*Active Vertex Color* on, with every object back at the world origin. One unit is one stud.

**Shrink it before committing** (optional, the site loads either version):

    npx @gltf-transform/cli meshopt src/scripts/scene/opening.glb src/scripts/scene/opening.glb

**High-quality still.** The first command writes an uncompressed model, which every Blender version can read:

    blender -b -P blender/build_opening.py -- --no-pile
    node blender/layout.mjs > layout.json
    blender -b -P blender/render_still.py -- layout.json still.png 256 2400
