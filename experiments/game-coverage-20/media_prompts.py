"""A reproducible joint HUD + world edit for each game and three original video prompts."""
from run_batch import GAMES, prompts

CHANGES = {
    "cs2": "Hang a long cobalt blue cloth over the stone balcony at the left of the courtyard.",
    "fh5": "Repaint the foreground blue car bright yellow, including the reflections on the wet road.",
    "efootball": "Change the white team's kit to bright orange on all its visible players. Leave the blue team blue.",
    "lol": "Add a prominent purple crystal outcrop at the forest edge beside the lane.",
    "btd6": "Add one yellow windmill with red sails on the grass next to a curve of the path.",
    "openttd": "Add a small red-roofed station building beside the railway.",
    "minecraft": "Add a bright red block-built tent on the grassy bank near the bridge.",
    "stardew": "Add two white chickens on the grass next to the shed.",
    "subnautica": "Add a large orange fan coral rooted on the left ledge.",
    "stepmania": "Change the playfield backdrop to a glowing violet wireframe mountain range.",
    "vesper-ash": "Change the nearest courier's saffron coat to bright cyan. Keep the other courier's coat unchanged.",
    "lattice-gliders": "Recolor the leading foreground fabric wing coral red with two white stripes.",
    "gloam-beacon": "Add one large turquoise clay mushroom near the outer path, retaining all lamp towers.",
    "siltfold-harbor": "Add a bright yellow gantry crane at the water's edge beside the warehouses.",
    "seam-kingdoms": "Add one raised, embroidered evergreen tree on an empty hex near the selected guard.",
    "oreloom": "Add a conspicuous cluster of luminous blue crystals on the ledge to the miner's right.",
    "rindcourt": "Turn the central playing surface cobalt blue, keeping its boundary lines and all four athletes.",
    "fallow-folds": "Change the blue marble to a polished ruby-red marble without shifting it.",
    "garnet-freight": "Redraw the selected coil icon in bright copper with a cyan electric glow around the coil.",
    "hush-tuner": "Change just the AUDIO tab's active accent and underline from indigo to vivid teal.",
}
VIDEOS = [
    ("v-coast", "Coastline Relay", "a photorealistic coastal time trial, stable low chase camera following a red coupe rounding a sunny cliff road, road markings moving past, turquoise ocean to the right",
     "bottom-right SPEED", "118", "96", "2/3", "LAP 2/3", "Repaint the player's red coupe bright lime green."),
    ("v-summit","Summit Loop","a third-person hiking game. Track one hiker in an orange parka walking along a snowy pine ridge toward a timber cabin, full body clearly visible at medium distance",
     "top-left STAMINA", "74", "52", "3", "PACK 3", "Add a tall blue trail flag in the snow on the right of the hiker."),
    ("v-tide","Tide Arcade","a colorful hand-drawn side-scrolling platform game. A small turquoise robot jumps to another platform above the surf, pixel-art cliffs scroll slowly behind it",
     "upper-right COINS","36","48","2","STAGE 2","Add a red-and-white striped lighthouse on a distant cliff."),
]


def plan():
    sources = prompts(GAMES.with_name("games.json")) + prompts(GAMES.with_name("fictional-games.json"))
    rows = []
    for r in sources:
        if r["id"] not in CHANGES:
            continue
        topic = "fictional" if r.get("fictional") else "real"
        r.update(group_kind=topic, visual_change=CHANGES[r["id"]])
        if topic=="real":
            r["generation_prompt"] = (f"Generate a single, authentic-looking 16:9 PC gameplay screenshot of {r['game']}. "
                f"{r['style']}. Show {r['scene']}. Include {r['hud']}. "
                "Use normal playable camera scale and the game's native HUD placement. Make the requested values legible, one per widget. No screenshot borders or desktop.")
        edit = r['edit'].replace("only ", "").replace("just ", "").replace("company funds and map","company funds")
        r["edit_prompt"] = (f"Make both requested changes in one screenshot. (1) {edit} (2) {r['visual_change']} "
            "Preserve all unrelated pixels, gameplay composition, other HUD values and native glyph styling. No added captions.")
        rows.append(r)
    for uid,game,scene,target,before,after,unchanged,hud,visual in VIDEOS:
        rows.append(dict(id=uid,game=game,style=scene,target=target,before=before,after=after,unchanged=unchanged,
            group_kind="video",visual_change=visual,page_type="gameplay",
            generation_prompt=(f"One continuous full-screen 16:9 gameplay clip from {game}, an original game. Show {scene}. "
              f"Keep a clean, fixed native HUD: {target} {before} and {hud} in separate corners. "
              "Hold those labels and numbers steady, high contrast, large and readable. Smooth in-game motion. No cuts, logos, subtitles or borders."),
            edit_prompt=(f"Make two changes to this frame. Set {target} to {after}, preserve {hud}. {visual} "
                         "Preserve the camera, scene style and all other HUD details.")))
    return rows
