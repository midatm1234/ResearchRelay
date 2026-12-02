"""Agent-run hackathons and workshops on AI agents, MCP, agent skills and OKF.

Organizers configure events in a web console; participants join with the event
token and learn from an adaptive tutor; one agent runs the schedule, supervises,
judges, and improves its teaching from participant feedback.
"""
from .service import Hackathon, HackathonError

__all__ = ['Hackathon', 'HackathonError']
