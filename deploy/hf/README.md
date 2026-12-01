# Free hosting on Hugging Face Spaces (no credit card)

Each app = one Space. Public URL: `https://<user>-<space>.hf.space`.
Limits: the disk resets on restart (WattWise re-seeds its demo data on every start), and free Spaces sleep
after about 48 h idle (the first visit wakes them).

## Pick the SDK your account offers
- **Docker available:** create the Space with SDK Docker and build the bundle with
  `bash deploy/hf/make-bundle.sh wattwise /tmp/hf-wattwise`.
- **Only Static / Gradio offered (Docker is paid):** create the Space with SDK **Gradio** and build with the
  `gradio` flag: `bash deploy/hf/make-bundle.sh wattwise /tmp/hf-wattwise gradio`.
  The Space just runs `python app.py`, which starts our FastAPI app on port 7860 (gradio is never imported).
  Static does not work: the apps need a Python backend.

## Steps
1. Create an account at huggingface.co and an access token with **write** scope (Settings -> Access Tokens).
2. Create two Spaces (huggingface.co/new-space), hardware **CPU basic (free)**, visibility **Public**:
   `wattwise-lab` and `f1-setup-lab`.
3. For each app:
   ```bash
   bash deploy/hf/make-bundle.sh wattwise /tmp/hf-wattwise gradio    # drop "gradio" if you have Docker
   cd /tmp/hf-wattwise && git init -b main && git add . && git commit -m "deploy"
   git remote add space https://huggingface.co/spaces/<user>/wattwise-lab
   git push space main --force      # username: your HF user, password: the write token
   ```
   Repeat with `f1` (output dir `/tmp/hf-f1`) and the F1 Space.
4. Watch the Space's **Logs** tab until it shows Running, then open `/api/health` on the `.hf.space` URL.
