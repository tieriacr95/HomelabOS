"""Tests must never reach the agent running on the developer's own machine."""
import os

os.environ["HOMELAB_AGENT_URL"] = "http://127.0.0.1:9"
