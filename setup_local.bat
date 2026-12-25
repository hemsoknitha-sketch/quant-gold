@echo off
REM Local Windows E:\Gold-Quant — DEV / PAPER / MONITOR ONLY (never executor)
cd /d E:\Gold-Quant
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
if not exist config.json copy config.example.json config.json
if not exist .env copy .env.example .env
echo Edit .env: EXECUTOR_ROLE=monitor  CAPITAL_ENV=demo
echo Paper test:  .venv\Scripts\python -m quant_gold.main --mode paper
echo Tests:       .venv\Scripts\python -m unittest discover -s tests -v
pause
