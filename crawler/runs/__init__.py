"""Crawler Runs (Step2 PR2).

Run = one execution instance of a plan.

- Manual run: triggered by admin UI.
- Cron run: triggered by planner loop when a plan's cron fires.

This module intentionally keeps the DB surface small and explicit.
"""
