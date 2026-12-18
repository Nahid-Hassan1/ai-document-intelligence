# Run the project on your Mac (step by step)

Total time: about 30 minutes, most of it waiting for downloads. You type commands into the
**Terminal** app (press Cmd+Space, type "Terminal", press Enter). Copy each grey box, paste it,
press Enter, and wait until it finishes before the next one.

## 1. Install Docker Desktop (one time)
1. Go to https://www.docker.com/products/docker-desktop/ and download "Docker Desktop for Mac"
   (pick Apple Silicon if your Mac has an M1/M2/M3/M4 chip, otherwise Intel).
2. Open the downloaded file, drag Docker into Applications, open it, and accept the terms.
3. Wait until the whale icon in the top menu bar says "Docker Desktop is running".

## 2. Download the project
```
cd ~/Desktop
git clone https://github.com/Nahid-Hassan1/ai-document-intelligence.git
cd ai-document-intelligence
```
If the Mac asks to install "command line developer tools", click Install, then run the commands again.
If it asks for a GitHub password, sign in with your GitHub account in the browser window it opens.

## 3. Put your Gemini key in the settings file (never in chat)
```
cp .env.example .env
open -e .env
```
TextEdit opens. Change only these two lines, then save (Cmd+S) and close:
- `GEMINI_API_KEY=` → paste your Gemini key after the `=`
- `API_KEY=` → type any long random password after the `=` (for example 30 random letters)

The `.env` file stays on your Mac. It is excluded from GitHub, so the key is never uploaded.

## 4. Start everything
```
docker compose up --build -d
```
The first time takes 5–10 minutes. When it finishes, check that everything is up:
```
docker compose ps
```
All lines should say "running" or "healthy".

## 5. Check the AI connection
```
docker compose run --rm api python -m app.check_llm
```
It should end with "ALL CHECKS PASSED". If it says the model was not found, it prints the list of models your key
can use: open `.env` again, set `GEMINI_MODEL=` to a "flash" model from that list, save, and run
`docker compose up -d` and this check again. (Or just send me the printed model list; it has no secrets.)

## 6. Use the app
Open http://localhost:3000 in your browser. Try the files in
`backend/evaluation/demo_files` (Finder: Desktop → ai-document-intelligence → backend → evaluation → demo_files).
The API documentation page is at http://localhost:8000/docs.

## 7. Run the real accuracy test (Task 7)
```
docker compose run --rm -v ./backend/evaluation:/app/evaluation api python -m evaluation.run_eval --provider gemini --sleep 4
```
This takes about 10–20 minutes (it pauses between requests to stay inside the free limits).
The results land in `backend/evaluation/results/gemini/`. Tell me when it's done and I will put the
numbers into the report and the video script.

## Stopping and starting later
- Stop: `docker compose down` (your data is kept)
- Start again: open Docker Desktop, then `cd ~/Desktop/ai-document-intelligence` and `docker compose up -d`
