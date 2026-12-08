#!/bin/bash
# Harbor verifier: scores /logs/agent/report.json against /tests/case.json and writes
# /logs/verifier/reward.json. adtech_agents/ next to grade.py holds the scoring code.
PYTHONPATH=/tests python3 /tests/grade.py
