@echo off
REM Local = monitor/paper only. The VPS is the single executor.
cd /d E:\Gold-Quant
.venv\Scripts\python -m quant_gold.main --mode paper
pause
