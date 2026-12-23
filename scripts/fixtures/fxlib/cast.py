"""Looks for the fictional on-camera speakers."""
from .face import Look

CAST = {
    "maren": Look(skin=(236, 190, 160), hair=(120, 62, 34), style="long", eyes=(70, 105, 80), top=(46, 92, 96), seed=11, jaw=0.94),
    "theo": Look(skin=(222, 176, 146), hair=(96, 88, 84), style="short", beard=0.85, eyes=(80, 100, 120), top=(118, 84, 52), lips=(165, 95, 88), seed=12, jaw=1.08),
    "imogen": Look(skin=(128, 82, 58), hair=(28, 22, 22), style="curly", eyes=(52, 32, 22), top=(196, 142, 48), lips=(130, 58, 62), seed=13, jaw=0.95),
    "dez": Look(skin=(176, 124, 90), hair=(34, 28, 26), style="buzz", beard=0.5, eyes=(60, 40, 28), top=(70, 72, 84), lips=(146, 84, 78), seed=14, jaw=1.06),
    "ines": Look(skin=(214, 164, 130), hair=(40, 34, 36), style="bun", glasses=True, eyes=(66, 44, 30), top=(92, 52, 96), seed=15, jaw=0.95),
    "owen": Look(skin=(240, 200, 176), hair=(168, 104, 48), style="short", glasses=True, eyes=(84, 118, 140), top=(58, 84, 62), seed=16, jaw=1.0),
    "kit": Look(skin=(244, 206, 182), hair=(206, 170, 104), style="beanie", eyes=(70, 110, 130), top=(66, 58, 112), lips=(190, 98, 100), seed=17, jaw=0.95),
    "rafe": Look(skin=(108, 70, 48), hair=(24, 20, 20), style="short", beard=0.35, eyes=(46, 30, 22), top=(36, 40, 46), lips=(124, 66, 62), seed=18, jaw=1.04),
}
