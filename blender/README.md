# Scene models

Shared shapes (bricks, arm, solid-building tools) are in `parts.py`.

## Opening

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

## Michelin

The warehouse is a set of pictures for each screen shape, `wide` and `tall`: every lamp off, every lamp on, and the
light from each group of lamps. Run these for `wide`, then again for `tall`, with `1` in place of `0.75`
and `0.45` in place of `0.375`:

    blender -b -P blender/render_warehouse.py -- renders wide base 0.75 64
    blender -b -P blender/render_warehouse.py -- renders wide lights 0.375 64
    blender -b -P blender/render_warehouse.py -- renders wide all 0.75 64
    python blender/pack_warehouse.py renders

To look around the warehouse in Blender, use `blend` in place of `base`. It saves `renders/warehouse.blend`.

The last two numbers are size and quality. A graphics card is used automatically if there is one. For sharper
pictures on a fast card, try `1 512` for wide and `1.4 512` for tall.

The giant tire's tread is a small live model:

    blender -b -P blender/build_michelin.py

If you change its size, update the numbers at the top of `src/scripts/scene/michelin.ts` too.

## C4IS

The robots are in `robots.py`, the scene and camera in `render_c4is.py`. Check the robots up close, then render:

    blender -b -P blender/render_c4is.py -- renders look 64
    blender -b -P blender/render_c4is.py -- renders/c4is 1 96

Finished frames are skipped, so a stopped render picks up where it left off. Delete the folder after changing the scene.
