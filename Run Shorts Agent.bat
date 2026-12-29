@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo ERROR: Project virtual environment not found.
    echo Expected: "%PYTHON%"
    pause
    exit /b 1
)

echo Select a workflow:
echo   1. Gameplay highlights
echo   2. Game trivia, lore, or news Short
choice /c 12 /n /m "Enter 1 or 2: "
if errorlevel 2 goto game_explainer

:choose_source
echo Select a video source:
echo   1. YouTube link
echo   2. Twitch link
echo   3. Local video file
echo.
set /p SOURCE_TYPE=Enter 1, 2, or 3: 

if "%SOURCE_TYPE%"=="1" goto enter_source
if "%SOURCE_TYPE%"=="2" goto enter_source
if "%SOURCE_TYPE%"=="3" goto enter_source
echo Please choose 1, 2, or 3.
echo.
goto choose_source

:enter_source
echo.
set /p SOURCE=Paste the link or local path (without surrounding quotes): 
if not defined SOURCE (
    echo ERROR: No source was entered.
    pause
    exit /b 1
)

if "%SOURCE_TYPE%"=="3" if not exist "%SOURCE%" (
    echo ERROR: Local video file not found: "%SOURCE%"
    echo Relative paths are resolved from this project folder.
    pause
    exit /b 1
)

echo.
echo Select the maximum number of Shorts to generate (1-8).
choice /c 12345678 /n
set "MAX_CLIPS=%ERRORLEVEL%"
echo Selected limit: %MAX_CLIPS%
echo.

echo Select the AI clip selector:
echo   1. Ollama Qwen (local, default)
echo   2. Gemini (Google API)
echo   3. OpenAI API
echo   4. GitHub Copilot
echo   5. Google Antigravity CLI
choice /c 12345 /n
if errorlevel 5 goto choose_antigravity
if errorlevel 4 goto choose_copilot
if errorlevel 3 goto choose_openai
if errorlevel 2 goto choose_gemini
set "SELECTOR=ollama"
goto selector_chosen

:choose_gemini
set "SELECTOR=gemini"
echo.
echo Gemini sends transcript snippets, trends, and available channel analytics to Google.
echo The raw video remains local.
choice /c YN /n /m "Continue with Gemini? "
if errorlevel 2 goto cancel_gemini
goto selector_chosen

:choose_openai
set "SELECTOR=openai"
echo.
echo OpenAI receives transcript snippets, trends, and available channel analytics.
echo The raw video remains local.
choice /c YN /n /m "Continue with OpenAI? "
if errorlevel 2 goto cancel_openai
goto selector_chosen

:choose_copilot
set "SELECTOR=copilot"
goto confirm_agent

:choose_antigravity
set "SELECTOR=antigravity"

:confirm_agent
echo.
echo %SELECTOR% receives transcript snippets, trends, and available channel analytics.
echo The raw video remains local. Usage may consume credits or incur charges.
choice /c YN /n /m "Continue? "
if errorlevel 2 exit /b 0

:selector_chosen
echo.
set "FEEDBACK_ARG="
choice /c YN /n /m "Review clips and save local training feedback? "
if errorlevel 2 goto feedback_chosen
set "FEEDBACK_ARG=--collect-feedback"

:feedback_chosen
"%PYTHON%" "%~dp0shorts_agent.py" --source "%SOURCE%" --max-clips %MAX_CLIPS% --selector %SELECTOR% %FEEDBACK_ARG%
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo Shorts Agent exited with error code %EXIT_CODE%.
)

echo.
pause
exit /b %EXIT_CODE%

:cancel_gemini
echo Gemini selection cancelled.
pause
exit /b 0

:cancel_openai
echo OpenAI selection cancelled.
pause
exit /b 0

:game_explainer
echo.
echo Research uses programmatic news and encyclopedia APIs. No browser is opened.
echo Kokoro narration runs locally without an API key; first use downloads model weights.
echo.
echo Select the AI model for writing the sourced script:
echo   1. Ollama Qwen (local, default)
echo   2. Gemini (Google API)
echo   3. OpenAI API
echo   4. GitHub Copilot
echo   5. Google Antigravity CLI
choice /c 12345 /n
if errorlevel 5 goto game_antigravity
if errorlevel 4 goto game_copilot
if errorlevel 3 goto game_openai
if errorlevel 2 goto game_gemini
set "GAME_SELECTOR=ollama"
goto game_selector_chosen

:game_gemini
set "GAME_SELECTOR=gemini"
goto game_selector_chosen

:game_openai
set "GAME_SELECTOR=openai"
goto game_selector_chosen

:game_copilot
set "GAME_SELECTOR=copilot"
goto game_selector_chosen

:game_antigravity
set "GAME_SELECTOR=antigravity"

:game_selector_chosen
echo.
echo Select the narration voice provider:
echo   1. Kokoro (local, no API quota)
echo   2. ElevenLabs (cloud, uses account quota)
choice /c 12 /n
if errorlevel 2 goto game_elevenlabs
set "GAME_TTS_PROVIDER=kokoro"
goto game_tts_chosen

:game_elevenlabs
set "GAME_TTS_PROVIDER=elevenlabs"

:game_tts_chosen
"%PYTHON%" "%~dp0shorts_agent.py" --mode game-explainer --selector %GAME_SELECTOR% --tts-provider %GAME_TTS_PROVIDER%
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Game explainer exited with error code %EXIT_CODE%.
)
echo.
pause
exit /b %EXIT_CODE%
