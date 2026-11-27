# Putting CodeAtlas online (Render, free tier)

1. Make a free GitHub account, then create a new empty repository named `codeatlas`.
2. In PowerShell inside the project folder:
   ```
   git init
   git add .
   git commit -m "CodeAtlas"
   git branch -M main
   git remote add origin https://github.com/<your-username>/codeatlas.git
   git push -u origin main
   ```
3. Make a free account at render.com and sign in with GitHub.
4. New > Web Service > pick the `codeatlas` repo. Render reads `render.yaml` / the Dockerfile. Choose the Free plan and deploy.
5. After the build (3-5 minutes) Render gives you a URL like `https://codeatlas.onrender.com`.

Notes
- Free services sleep after ~15 minutes idle; the first visit then takes about a minute. Open the site before a demo.
- Uploaded projects live in memory/temp storage and disappear on restart. That is expected.
- To enable AI explanations: Render dashboard > Environment > add `ANTHROPIC_API_KEY`. Rate limits (30 AI requests/minute per visitor) protect your key; change with `CODEATLAS_RATE_AI`. Leave it unset for a free, heuristic-only site.
- Test the container locally first (needs Docker): `docker build -t codeatlas .` then `docker run -p 8000:8000 codeatlas`.
- Other hosts: Hugging Face Spaces (Docker, set `PORT=7860`), Railway, or Fly.io all work with the same Dockerfile.
