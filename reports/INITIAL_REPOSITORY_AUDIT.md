# Initial audit

Clean main at efc9a67 following 2c7e3d6. No AGENTS.md, CI or pyproject. Created feature/multi-agent-quant-system after baseline. Prior JSON selects 0.5373754152823921 without features. src/live.py rejects non-PRICE columns. PatternConfig permits 10 while flags index i−20. eligible_chain uses close even with unadjusted_close present. Negative optimization results and 25-session validation need independent checks. Simulation uses completed sessions.
