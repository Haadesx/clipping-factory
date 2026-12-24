# Sample video

`bakery-podcast.mp4` is a self-made 8:36 podcast: drawn hosts, computer voices, our own script. No real person, brand or outside footage is in it. Anyone may cut it to try the
factory. The script and labels are in `tests/fixtures/longform/pod_late_checkout*`; the labels are never read by the pipeline.

`clipfactory quickstart` makes three clips from it without asking anybody, because this permission comes with the repository. The permission names the file by its SHA-256
(`src/clipfactory/orchestrator/sample.py`); the rules refuse every other file under it, whatever it is called and whoever confirms it. Clips from `quickstart` stay in
`<data>/quickstart` and cannot be packaged or posted. To practise the whole way, approval included, `clipfactory operator setup` offers the same permission for the real factory:

```
clipfactory add examples/bakery-podcast.mp4 --creator clipfactory-sample --grant bundled-sample
```
