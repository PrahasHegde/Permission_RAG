@echo off
REM One-click launcher: sets up Python + UI if needed, indexes the sample docs once,
REM and starts the app in demo mode. Usage: start.bat [port]   (default 8000)
setlocal
cd /d "%~dp0"
set PORT=%1
if "%PORT%"=="" set PORT=8000

REM ---- Python env ----
if not exist ".venv\Scripts\python.exe" (
  echo [setup] creating virtualenv...
  python -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :fail
)
".venv\Scripts\python.exe" -c "import pypdf, docx, multipart, jwt, cryptography, psycopg" >nul 2>nul
if errorlevel 1 (
  echo [setup] installing new dependencies...
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :fail
)
if not exist ".env" copy ".env.example" ".env" >nul

REM ---- Web UI (React) ----
if not exist "prag\static\dist\index.html" (
  where npm >nul 2>nul || (echo [error] Node.js is needed to build the UI once: https://nodejs.org & goto :fail)
  echo [setup] building the web UI...
  pushd web
  call npm install --no-audit --no-fund || (popd & goto :fail)
  call npm run build || (popd & goto :fail)
  popd
)

REM ---- Models: embeddings always run locally in Ollama ----
where ollama >nul 2>nul || (echo [error] Ollama is not installed: https://ollama.com/download & goto :fail)
ollama list >nul 2>nul || (echo [error] Ollama is not running. Open the Ollama app, then re-run. & goto :fail)
ollama list | findstr /b /c:"nomic-embed-text" >nul || ollama pull nomic-embed-text
findstr /r /c:"^GROQ_API_KEY=..*" /c:"^OPENROUTER_API_KEY=..*" /c:"^LLM_API_KEY=..*" .env >nul 2>nul
if errorlevel 1 (
  echo [info] No hosted-LLM key in .env - using the local model. Add GROQ_API_KEY for faster answers.
  ollama list | findstr /b /c:"qwen2.5:7b" >nul || ollama pull qwen2.5:7b
) else (
  echo [info] Hosted LLM key found in .env.
)

set PRAG_DEMO_MODE=1

REM ---- Index sample documents (first run only) ----
if not exist "storage\qdrant" (
  echo [setup] indexing sample documents...
  ".venv\Scripts\python.exe" -m prag.cli ingest --reset || goto :fail
)

echo.
echo   App:  http://127.0.0.1:%PORT%      (Ctrl+C to stop)
echo.
start "" "http://127.0.0.1:%PORT%"
".venv\Scripts\python.exe" -m uvicorn prag.api:app --host 127.0.0.1 --port %PORT%
goto :eof

:fail
echo.
echo Startup failed - see the message above.
pause
exit /b 1
